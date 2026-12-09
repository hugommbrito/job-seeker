import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AiPage } from "@/pages/AiPage";
import { AiTaskPage } from "@/pages/AiTaskPage";
import { aiTask, overview } from "@/test/ai";
import { OWNER, renderPage } from "@/test/render";
import { json, serve } from "@/test/server";

const SETTINGS = {
  tasks: [
    {
      name: "fit-judge",
      label: "Judging a posting against your experience",
      alias: "fit-judge",
      effort: "medium",
      paused: false,
      default_alias: "fit-judge",
      default_effort: "medium",
      max_tokens: 16000,
      evaluations: {
        "candidate-haiku": {
          decision: "keep",
          undecided: ["precision@10"],
          max_drop: 0.05,
          cases: 40,
          set_name: "v1",
          ran_at: "2026-12-01T12:00:00Z",
        },
      },
      per_day: [
        { origin: "automatic", limit: null, default: null },
        { origin: "asked", limit: null, default: null },
      ],
    },
    {
      name: "email-classifier",
      label: "Reading an email",
      alias: "email-classifier",
      effort: "low",
      paused: false,
      default_alias: "email-classifier",
      default_effort: "low",
      max_tokens: 16000,
      evaluations: {},
      per_day: [{ origin: "automatic", limit: 40, default: 40 }],
    },
    {
      name: "writer",
      label: "Writing CV lines and cover letters",
      alias: "writer",
      effort: "high",
      paused: false,
      default_alias: "writer",
      default_effort: "high",
      max_tokens: 16000,
      evaluations: {},
      per_day: [{ origin: "asked", limit: null, default: null }],
    },
  ],
  aliases: [
    { alias: "fit-judge", model: "claude-opus-5-5", allowed: true },
    { alias: "candidate-sonnet", model: "claude-sonnet-5-5", allowed: false },
    { alias: "candidate-haiku", model: "claude-haiku-5-5", allowed: true },
  ],
  efforts: ["low", "medium", "high", "xhigh", "max"],
  limits: { daily_calls: 100, default_daily_calls: 100 },
  changes: [],
};

const HISTORY = {
  task: "fit-judge",
  days: [],
  changes: [{ key: "task:fit-judge", field: "alias", before: null, after: "candidate-haiku", changed_at: "2026-12-01T13:00:00Z" }],
};

function owned(extra: Record<string, (request: Request) => Response | Promise<Response>> = {}) {
  return serve({
    "GET /api/ai": () => json(200, overview({ can_configure: true, tasks: [aiTask()] })),
    "GET /api/ai/history": () => json(200, HISTORY),
    "GET /api/ai/calls": () => json(200, { items: [], next_before: null }),
    "GET /api/ai/settings": () => json(200, SETTINGS),
    "GET /api/ai/settings/rejudge": () =>
      json(200, {
        postings: 12,
        older_instructions: 5,
        alias: "fit-judge",
        model: "claude-opus-5-5",
        estimated_cost_usd: "1.80",
        days: 1,
      }),
    ...extra,
  });
}

async function bodies(requests: Request[], method: string) {
  return Promise.all(requests.filter((request) => request.method === method).map((request) => request.clone().json()));
}

describe("the owner's model settings", () => {
  it("asks before changing the model, with the last evaluation of the one chosen", async () => {
    document.cookie = "csrftoken=token";
    const requests = owned({ "PATCH /api/ai/settings/tasks": () => json(200, SETTINGS) });
    const user = userEvent.setup();
    renderPage(<AiTaskPage />, { path: "/operations/ai/fit-judge", route: "/operations/ai/:task", user: OWNER });

    const model = await screen.findByLabelText("Model");
    expect(within(model).getByRole("option", { name: /claude-sonnet-5-5.*not allowed by the key/ })).toBeInTheDocument();
    await user.selectOptions(model, "candidate-haiku");
    await user.click(screen.getByRole("button", { name: "Save" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/From claude-opus-5-5 to claude-haiku-5-5/)).toBeInTheDocument();
    expect(within(dialog).getByText(/keep the current model.*precision@10/)).toBeInTheDocument();
    expect(await bodies(requests, "PATCH")).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: "Change the model" }));
    expect(await bodies(requests, "PATCH")).toEqual([{ task: "fit-judge", alias: "candidate-haiku", effort: "" }]);

    // The change is in the audit trail, beside the history.
    expect(screen.getByText("alias: the default → candidate-haiku")).toBeInTheDocument();
  });

  it("warns beside an effort at which thinking can use the task's whole output limit", async () => {
    owned();
    const user = userEvent.setup();
    renderPage(<AiTaskPage />, { path: "/operations/ai/fit-judge", route: "/operations/ai/:task", user: OWNER });

    const effort = await screen.findByLabelText("Effort");
    const warning = /thinking can use this task's whole output limit of 16,000 tokens/;
    expect(screen.queryByText(warning)).not.toBeInTheDocument();
    await user.selectOptions(effort, "xhigh");
    expect(screen.getByText(/At effort xhigh/)).toHaveTextContent(warning);
    await user.selectOptions(effort, "max");
    expect(screen.getByText(/At effort max/)).toHaveTextContent(warning);
    await user.selectOptions(effort, "high");
    expect(screen.queryByText(warning)).not.toBeInTheDocument();
  });

  it("pauses only once asked, and judges again only once the count and the cost are agreed", async () => {
    document.cookie = "csrftoken=token";
    const requests = owned({
      "PATCH /api/ai/settings/tasks": () => json(200, SETTINGS),
      "POST /api/ai/settings/rejudge": () => json(200, { queued: 12 }),
    });
    const user = userEvent.setup();
    renderPage(<AiTaskPage />, { path: "/operations/ai/fit-judge", route: "/operations/ai/:task", user: OWNER });

    await user.click(await screen.findByRole("button", { name: "Pause this task" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Pause" }));
    expect(await bodies(requests, "PATCH")).toEqual([{ task: "fit-judge", paused: true }]);

    expect(
      await screen.findByText(
        /12 judged posting\(s\) got their verdicts from another model than claude-opus-5-5, or from earlier instructions to the judge \(5 of them\)\./,
      ),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Judge them again…" }));
    const dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Judge 12 again" });
    expect(confirm).toBeDisabled();
    await user.click(within(dialog).getByLabelText(/I understand this spends about US\$ 1\.80/));
    await user.click(confirm);
    expect(await bodies(requests, "POST")).toEqual([{ postings: 12 }]);
    expect(await screen.findByText(/12 posting\(s\) put back in line/)).toBeInTheDocument();
  });

  it("tries one call on another model only once told what it costs, and shows both answers", async () => {
    document.cookie = "csrftoken=token";
    const call = {
      id: 77, task: "fit-judge", created_at: "2026-12-02T14:00:00Z", model: "claude-opus-5-5", alias: "fit-judge",
      effort: "medium", outcome: "ok", error: "", prompt_version: "fit-v1", entity_type: "posting_score", entity_id: 12,
      input_tokens: 1200, output_tokens: 300, cache_read_tokens: 0, cache_write_tokens: 0, cost_usd: "0.0108",
      latency_ms: 8000,
    };
    let sent = false;
    const detail = () => ({
      ...call,
      response: { seniority: "match" },
      prompt: { status: "identical", system: "Rubric.", content: "Title: Data Analyst", output: "FitVerdict", note: "" },
      trial_costs: { "candidate-haiku": "0.0003", "candidate-sonnet": "0.0054" },
      alternatives: sent
        ? [{ id: 78, alias: "candidate-haiku", model: "claude-haiku-5-5", effort: "high", created_at: "2026-12-02T15:00:00Z", cost_usd: "0.0003", same_input: true, response: { seniority: "below" } }]
        : [],
    });
    const requests = owned({
      "GET /api/ai/calls": () => json(200, { items: [call], next_before: null }),
      "GET /api/ai/calls/77": () => json(200, detail()),
      "POST /api/ai/settings/calls/77/try": () => {
        sent = true;
        return json(202, { queued: true });
      },
    });
    const user = userEvent.setup();
    renderPage(<AiTaskPage />, { path: "/operations/ai/fit-judge", route: "/operations/ai/:task", user: OWNER });

    await user.click(await screen.findByRole("button", { name: /Dec/ }));
    const dialog = await screen.findByRole("dialog");
    await user.selectOptions(await within(dialog).findByLabelText("Model"), "candidate-haiku");
    // The effort starts at the call's own, and can be changed for the trial alone.
    const effort = within(dialog).getByLabelText("Effort");
    expect(effort).toHaveValue("medium");
    // A trial at an effort that may spend the whole limit says so before it is sent.
    await user.selectOptions(effort, "max");
    expect(within(dialog).getByText(/At effort max, thinking can use this task's whole output limit/)).toBeInTheDocument();
    await user.selectOptions(effort, "high");
    expect(within(dialog).queryByText(/whole output limit/)).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Send to claude-haiku-5-5…" }));
    expect(
      within(dialog).getByText(/a real call, paid for.*about US\$ 0\.0003 with claude-haiku-5-5 at effort high/),
    ).toBeInTheDocument();
    expect(await bodies(requests, "POST")).toEqual([]);
    await user.click(within(dialog).getByRole("button", { name: "Send it" }));
    expect(await bodies(requests, "POST")).toEqual([{ alias: "candidate-haiku", effort: "high" }]);
    expect(await within(dialog).findByText(/claude-haiku-5-5 · effort high · US\$ 0\.0003/)).toBeInTheDocument();
    expect(within(dialog).getByText("This call · claude-opus-5-5 · effort medium")).toBeInTheDocument();
    expect(within(dialog).getByText(/"seniority": "below"/)).toBeInTheDocument();
    expect(within(dialog).getByText(/"seniority": "match"/)).toBeInTheDocument();
  });

  it("says what to do about a call that failed for want of credit", async () => {
    const call = {
      id: 81, task: "fit-judge", created_at: "2026-12-06T22:12:00Z", model: "", alias: "fit-judge",
      effort: "medium", outcome: "error", error: "http_400_credit_balance_too_low", prompt_version: "fit-v1",
      entity_type: "posting_score", entity_id: 12, input_tokens: 0, output_tokens: 0, cache_read_tokens: 0,
      cache_write_tokens: 0, cost_usd: null, latency_ms: null,
    };
    owned({
      "GET /api/ai/calls": () => json(200, { items: [call], next_before: null }),
      "GET /api/ai/calls/81": () =>
        json(200, {
          ...call,
          response: null,
          prompt: { status: "identical", system: "Rubric.", content: "Title: Data Analyst", output: "FitVerdict", note: "" },
          trial_costs: {},
          alternatives: [],
        }),
    });
    const user = userEvent.setup();
    renderPage(<AiTaskPage />, { path: "/operations/ai/fit-judge", route: "/operations/ai/:task", user: OWNER });

    await user.click(await screen.findByRole("button", { name: /Dec/ }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("Reason: http_400_credit_balance_too_low")).toBeInTheDocument();
    expect(within(dialog).getByText(/no credit left.*Buy credit in the Anthropic Console/)).toBeInTheDocument();
  });

  it("sets each task's own limits, sending only the ones changed, and says what is kept", async () => {
    document.cookie = "csrftoken=token";
    const requests = owned({ "PUT /api/ai/settings/limits": () => json(200, SETTINGS) });
    const user = userEvent.setup();
    renderPage(<AiPage />, { path: "/operations/ai", route: "/operations/ai", user: OWNER });

    await user.click(await screen.findByText("Change the daily limits"));
    const judgeScheduled = await screen.findByLabelText("Judging a posting against your experience, on a schedule");
    expect(screen.getByLabelText("Reading an email, on a schedule")).toHaveValue("40");
    // The writer is only ever asked for: it has no scheduled limit to set.
    expect(screen.queryByLabelText("Writing CV lines and cover letters, on a schedule")).not.toBeInTheDocument();
    const form = within(judgeScheduled.closest("form")!);
    expect(form.getByText(/Judging a posting against your experience has no limit of its own/)).toBeInTheDocument();

    await user.type(judgeScheduled, "50");
    expect(form.getByText(/add up to 90 of the 100 calls, so at least 10 are kept/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Writing CV lines and cover letters, when you ask"), "30");
    await user.click(screen.getByRole("button", { name: "Save the limits" }));
    await vi.waitFor(async () =>
      expect(await bodies(requests, "PUT")).toEqual([
        {
          daily_calls: 100,
          tasks: [
            { task: "fit-judge", automatic_per_day: 50 },
            { task: "writer", asked_per_day: 30 },
          ],
        },
      ]),
    );
  });

  it("shows a member the budget and no settings", async () => {
    serve({
      "GET /api/ai": () =>
        json(
          200,
          overview({
            budget: { spend_usd: "17.5", max_budget_usd: "20", resets_at: "2026-12-29T00:00:00Z", checked_at: "2026-12-02T14:00:00Z", error: "" },
          }),
        ),
    });
    renderPage(<AiPage />, { path: "/operations/ai", route: "/operations/ai" });
    const meter = await screen.findByRole("meter", { name: "The gateway's budget, every member together" });
    expect(meter).toHaveAttribute("aria-valuenow", "17.5");
    expect(screen.queryByText("Change the daily limits")).not.toBeInTheDocument();
  });
});
