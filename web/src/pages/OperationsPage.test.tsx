import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { OperationsPage } from "@/pages/OperationsPage";
import { renderPage } from "@/test/render";
import { overview, aiTask, totals } from "@/test/ai";
import { json, serve } from "@/test/server";

const TASK = {
  name: "sources.poll_boards",
  interval_seconds: 900,
  last_started_at: "2026-11-29T15:00:00Z",
  last_outcome: "ok",
  last_error: "",
  last_counts: { boards: 2 },
  last_success_at: "2026-11-29T15:00:01Z",
  runs_last_day: 96,
  failures_last_day: 0,
  overdue: false,
  model_tasks: [],
};

const SOURCE = {
  source: "lever",
  paused: false,
  pause_reason: "",
  paused_until: null,
  consecutive_failures: 0,
  last_run_at: "2026-11-29T15:00:00Z",
  last_outcome: "ok",
  last_error: "",
  runs_last_day: 4,
  failures_last_day: 0,
  last_success_at: "2026-11-29T15:00:00Z",
};

function page() {
  renderPage(<OperationsPage />, { route: "/operations", path: "/operations" });
}

describe("OperationsPage", () => {
  it("says which source is paused and why, and which task is overdue", async () => {
    serve({
      "GET /api/ai": () => json(200, overview()),
      "GET /api/operations": () =>
        json(200, {
          now: "2026-11-29T15:05:00Z",
          tasks: [
            TASK,
            { ...TASK, name: "operations.housekeeping", interval_seconds: 86400, overdue: true, last_success_at: null },
          ],
          sources: [
            SOURCE,
            {
              ...SOURCE,
              source: "greenhouse",
              paused: true,
              pause_reason: "http_429",
              paused_until: "2026-11-29T21:00:00Z",
              last_outcome: "paused",
              last_error: "http_429",
              failures_last_day: 1,
            },
          ],
        }),
    });
    page();
    const paused = (await screen.findByText("Greenhouse")).closest("tr")!;
    expect(within(paused).getByText("Paused")).toBeInTheDocument();
    expect(within(paused).getByText(/it answered 429, too many requests/)).toBeInTheDocument();
    const reading = screen.getByText("Lever").closest("tr")!;
    expect(within(reading).getByText("Being read")).toBeInTheDocument();
    expect(within(reading).getByText("4 reading(s), 0 not ok")).toBeInTheDocument();

    const overdue = screen.getByText("operations.housekeeping").closest("tr")!;
    expect(within(overdue).getByText("Overdue")).toBeInTheDocument();
    expect(within(overdue).getByText("24 h")).toBeInTheDocument();
    expect(within(overdue).getByText("Never")).toBeInTheDocument();
    expect(within(screen.getByText("sources.poll_boards").closest("tr")!).getByText("15 min")).toBeInTheDocument();
  });

  it("puts the model calls first and marks the work that calls a model", async () => {
    serve({
      "GET /api/operations": () =>
        json(200, {
          now: "2026-11-29T15:05:00Z",
          tasks: [TASK, { ...TASK, name: "ranking.rank", model_tasks: ["extractor", "fit-judge"] }],
          sources: [],
        }),
      "GET /api/ai": () =>
        json(
          200,
          overview({
            last_day: totals({ calls: 42, cost_usd: "1.2345" }),
            limits: { daily_calls: 100, daily_calls_used: 85, mail_reads: 40, mail_reads_used: 3, judged_per_day: 20 },
            tasks: [aiTask({ last_day: totals({ failed: 2 }) })],
          }),
        ),
    });
    page();
    expect(await screen.findByText("Model calls, last 24 hours: 42, US$ 1.23")).toBeInTheDocument();
    const meter = screen.getByRole("meter", { name: "Your calls that reached the model" });
    expect(meter).toHaveAttribute("aria-valuenow", "85");
    expect(screen.getByRole("link", { name: "Judging a posting against your experience" })).toHaveAttribute(
      "href",
      "/operations/ai/fit-judge",
    );
    const ranking = screen.getByText("ranking.rank").closest("tr")!;
    expect(within(ranking).getByRole("link", { name: "Model calls: extractor" })).toHaveAttribute(
      "href",
      "/operations/ai/extractor",
    );
    expect(within(screen.getByText("sources.poll_boards").closest("tr")!).queryByText(/AI ·/)).toBeNull();
  });

  it("tells anyone else that it is not theirs to see", async () => {
    serve({
      "GET /api/operations": () => json(403, { detail: "Only the owner can see this." }),
      "GET /api/ai": () => json(200, overview()),
    });
    page();
    expect(await screen.findByRole("alert")).toHaveTextContent("Only the owner can see this.");
  });
});
