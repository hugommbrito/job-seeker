import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { OperationsPage } from "@/pages/OperationsPage";
import { renderPage } from "@/test/render";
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

  it("tells anyone else that it is not theirs to see", async () => {
    serve({ "GET /api/operations": () => json(403, { detail: "Only the owner can see this." }) });
    page();
    expect(await screen.findByRole("alert")).toHaveTextContent("Only the owner can see this.");
  });
});
