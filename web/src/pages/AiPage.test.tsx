import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { AiPage } from "@/pages/AiPage";
import { AiTaskPage } from "@/pages/AiTaskPage";
import { aiTask, overview, totals } from "@/test/ai";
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
            limits: { daily_calls: 100, daily_calls_used: 12, mail_reads: 40, mail_reads_used: 2, judged_per_day: 20 },
            tasks: [
              aiTask({
                last_day: totals({ answered: 10, failed: 1, cost_usd: "0.3" }),
                last_month: totals({ cost_per_answer: "0.03", cache_hit_rate: 0.42 }),
              }),
              aiTask({ name: "embedder", label: "Ordering postings by closeness", model: "text-embedding-3-large", effort: "", configurable: false }),
            ],
          }),
        ),
    });
    renderPage(<AiPage />, { route: "/operations/ai", path: "/operations/ai" });
    expect(await screen.findByText("Last 24 hours: 12 call(s), US$ 0.4000")).toBeInTheDocument();
    expect(screen.getByRole("meter", { name: "Emails read" })).toHaveAttribute("aria-valuenow", "2");
    const judge = screen.getByRole("link", { name: "Judging a posting against your experience" }).closest("li")!;
    expect(within(judge).getByText("10 answered, 1 failed")).toBeInTheDocument();
    expect(within(judge).getByText("42%")).toBeInTheDocument();
    expect(within(judge).getByText("claude-opus-5-5 · medium effort")).toBeInTheDocument();
    expect(screen.getByText("text-embedding-3-large")).toBeInTheDocument();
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
