import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AiPage } from "@/pages/AiPage";
import { AiTaskPage } from "@/pages/AiTaskPage";
import { aiTask, dashboard, overview, totals } from "@/test/ai";
import { renderPage } from "@/test/render";
import { json, serve } from "@/test/server";

function day(date: string, overrides: Record<string, unknown> = {}) {
  return { day: date, answered: 0, failed: 0, not_sent: 0, input_tokens: 0, output_tokens: 0, cost_usd: "0", ...overrides };
}

const CALL = {
  id: 77,
  task: "fit-judge",
  created_at: "2026-12-02T14:00:00Z",
  model: "claude-opus-5-5",
  outcome: "ok",
  error: "",
  prompt_version: "fit-v1",
  entity_type: "posting_score",
  entity_id: 12,
  input_tokens: 1200,
  output_tokens: 300,
  cache_read_tokens: 4000,
  cache_write_tokens: 0,
  cost_usd: "0.0123",
  latency_ms: 8400,
};

describe("AiPage", () => {
  it("shows each model task with the last day, the month and the limits", async () => {
    serve({
      "GET /api/ai": () =>
        json(
          200,
          overview({
            last_day: totals({ calls: 12, cost_usd: "0.4" }),
            limits: { daily_calls: 100, daily_calls_used: 12, judged_per_day: 20 },
            tasks: [
              aiTask({
                per_day: [
                  { origin: "automatic", limit: 60, used: 9 },
                  { origin: "asked", limit: null, used: 1 },
                ],
                last_day: totals({ answered: 10, failed: 1, cost_usd: "0.3" }),
                last_month: totals({ cost_per_answer: "0.03", cache_hit_rate: 0.42 }),
              }),
              aiTask({
                name: "email-classifier",
                label: "Reading an email",
                per_day: [{ origin: "automatic", limit: 30, used: 2 }],
              }),
              aiTask({
                name: "embedder",
                label: "Ordering postings by closeness",
                model: "text-embedding-3-large",
                effort: "",
                configurable: false,
                per_day: [],
              }),
            ],
          }),
        ),
    });
    renderPage(<AiPage />, { route: "/operations/ai", path: "/operations/ai" });
    expect(await screen.findByText("Last 24 hours: 12 calls, US$ 0.4000")).toBeInTheDocument();
    // The schedule's own limits add up to 90, so 10 of the 100 stay for what the person asks.
    expect(screen.getByText("Calls kept for what you ask")).toBeInTheDocument();
    expect(screen.getByText(/add up to 90 of the 100 calls, so at least 10 are kept/)).toBeInTheDocument();
    const judge = screen.getByRole("link", { name: "Judging a posting against your experience" }).closest("li")!;
    expect(within(judge).getByText("On a schedule, 24 h").nextSibling).toHaveTextContent("9 of 60");
    expect(within(judge).getByText("When you ask, 24 h").nextSibling).toHaveTextContent("1, no limit of its own");
    expect(within(judge).getByText("10 answered, 1 failed")).toBeInTheDocument();
    expect(within(judge).getByText("42%")).toBeInTheDocument();
    expect(within(judge).getByText("claude-opus-5-5 · medium effort")).toBeInTheDocument();
    expect(screen.getByText("text-embedding-3-large")).toBeInTheDocument();
  });
});

describe("the dashboard", () => {
  it("compares the period with the one before, and groups the calls as asked", async () => {
    const requests = serve({
      "GET /api/ai": () => json(200, overview()),
      "GET /api/ai/dashboard": () => json(200, dashboard()),
    });
    const user = userEvent.setup();
    renderPage(<AiPage />, { route: "/operations/ai", path: "/operations/ai" });

    const cost = (await screen.findByText("up 50% on the 30 days before")).parentElement!;
    expect(within(cost).getByText("Cost")).toBeInTheDocument();
    expect(within(cost).getByText("US$ 3.00")).toBeInTheDocument();
    expect(screen.getByText(/at this pace, US\$ 18.60 by the end of the month/)).toBeInTheDocument();
    expect(screen.getByText(/14 not sent; up 27 points on the 30 days before/)).toBeInTheDocument();
    expect(screen.getByText(/42% of the cost was work you asked for/)).toBeInTheDocument();
    expect(screen.getByText(/The busiest hour is 7:00, with 40 calls/)).toBeInTheDocument();
    expect(screen.getByText("The task's own daily limit was reached")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Cost a day/ })).toBeInTheDocument();

    const where = screen.getByRole("heading", { name: "Where it went" }).closest("[data-slot=card]") as HTMLElement;
    expect(within(where).getAllByText("Writing CV lines and cover letters").length).toBeGreaterThan(0);
    await user.click(within(where).getByRole("tab", { name: "By model" }));
    expect(within(where).getAllByText("claude-opus-5-5").length).toBeGreaterThan(0);
    await user.click(within(where).getByRole("tab", { name: "Calls" }));
    expect(within(where.querySelector("ul")!).getByText("46")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: "7 days" }));
    await vi.waitFor(() =>
      expect(requests.some((request) => new URL(request.url).searchParams.get("days") === "7")).toBe(true),
    );
  });

  it("says so when there were no calls", async () => {
    serve({
      "GET /api/ai": () => json(200, overview()),
      "GET /api/ai/dashboard": () => json(200, dashboard({ totals: totals() })),
    });
    renderPage(<AiPage />, { route: "/operations/ai", path: "/operations/ai" });
    expect(await screen.findByText("No model calls in these days")).toBeInTheDocument();
  });
});

describe("the calls kept for what a person asks", () => {
  it("says none are kept while a scheduled task has no limit of its own", async () => {
    serve({ "GET /api/ai": () => json(200, overview()) });
    renderPage(<AiPage />, { route: "/operations/ai", path: "/operations/ai" });
    expect(
      await screen.findByText(/Judging a posting against your experience has no limit of its own on a schedule/),
    ).toBeInTheDocument();
    expect(screen.getByText("None")).toBeInTheDocument();
  });
});

describe("AiTaskPage", () => {
  it("charts the days, lists the calls and opens one with what came back, as text", async () => {
    serve({
      "GET /api/ai": () => json(200, overview({ tasks: [aiTask({ last_month: totals({ errors: { cyber: 2 } }) })] })),
      "GET /api/ai/history": () =>
        json(200, {
          task: "fit-judge",
          days: [day("2026-12-01", { answered: 3, failed: 1, cost_usd: "0.05" }), day("2026-12-02")],
          changes: [],
        }),
      "GET /api/ai/calls": () => json(200, { items: [CALL], next_before: null }),
      "GET /api/ai/calls/77": () =>
        json(200, {
          ...CALL,
          response: { risks: ["<b>Asks for French</b>"], seniority: "match" },
          alias: "fit-judge",
          alternatives: [],
          trial_costs: {},
          prompt: {
            status: "identical",
            system: "You judge a posting against the evidence.",
            content: "Title: Data Analyst\n<posting>\n<img src=x>We need SQL.\n</posting>",
            output: "FitVerdict",
            note: "",
          },
        }),
    });
    const user = userEvent.setup();
    renderPage(<AiTaskPage />, { path: "/operations/ai/fit-judge", route: "/operations/ai/:task" });

    expect(await screen.findByRole("heading", { name: "Judging a posting against your experience" })).toBeInTheDocument();
    expect(screen.getByText("cyber")).toBeInTheDocument();
    // Two charts, never two scales on one, and the same numbers as a table.
    expect(await screen.findByRole("img", { name: "Calls a day" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Cost a day" })).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Legend" })).getAllByRole("listitem")).toHaveLength(3);
    const table = screen.getByText("Show the days as a table").closest("details")!;
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    // A bar says its day and its numbers on focus.
    expect(screen.getByLabelText(/3 answered, 1 failed, 0 not sent/)).toBeInTheDocument();

    await user.click(await screen.findByRole("button", { name: /Dec/ }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/"seniority": "match"/)).toBeInTheDocument();
    // What the model sent back is shown as text: its markup is not markup.
    expect(within(dialog).getByText(/<b>Asks for French<\/b>/)).toBeInTheDocument();
    expect(dialog.querySelector("b")).toBeNull();
    expect(within(dialog).getByText("US$ 0.0123")).toBeInTheDocument();

    // What was sent, checked against the call, and the posting's own markup kept as text.
    expect(within(dialog).getByText(/Exactly what was sent/)).toBeInTheDocument();
    expect(within(dialog).getByText(/<img src=x>We need SQL\./)).toBeInTheDocument();
    expect(dialog.querySelector("img")).toBeNull();
    expect(within(dialog).getByText(/answer asked for: FitVerdict/)).toBeInTheDocument();
  });
});
