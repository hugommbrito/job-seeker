import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { LabelsPage } from "@/pages/LabelsPage";
import { GUEST, renderPage } from "@/test/render";
import { empty, json, serve } from "@/test/server";

function item(overrides: Record<string, unknown> = {}) {
  return {
    id: 41,
    posting: {
      id: 7,
      title: "Data Analyst",
      company_name: "Example Corp",
      location_text: "Toronto, ON",
      workplace_type: "remote",
      employment_type: "full_time",
      url: "https://jobs.lever.co/examplecorp/abc",
      source: "lever",
      is_snippet: false,
      salary_min: null,
      salary_max: null,
      salary_currency: "",
      salary_period: "unknown",
      salary_origin: "none",
      published_at: null,
      first_seen_at: "2026-11-28T15:00:00Z",
    },
    description_text: "We need SQL.\nAnd dashboards.",
    stratum: "ruled_out",
    must_haves: [
      { id: "r1", quote: "3+ years of SQL" },
      { id: "r2", quote: "Dashboards in Power BI" },
    ],
    label: null,
    ...overrides,
  };
}

function sample(items: unknown[], labelled = { ruled_out: 0, not_judged: 0, judged: 0 }) {
  return { items, labelled, per_stratum: 15 };
}

function page(user?: typeof GUEST) {
  renderPage(<LabelsPage />, { route: "/feed/labels", path: "/feed/labels", user });
}

describe("LabelsPage", () => {
  it("takes a fit and a verdict on each must-have, and shows nothing of the ranking", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/labels/sample": () => json(200, sample([item()])),
      "PUT /api/labels/41": () => json(200, {}),
    });
    const user = userEvent.setup();
    page();

    expect(await screen.findByText(/We need SQL\./)).toBeInTheDocument();
    expect(screen.getByText("Example Corp · Toronto, ON · Remote")).toBeInTheDocument();
    // Where the posting stood is counted, never shown on the posting itself.
    const row = screen.getByRole("listitem");
    expect(within(row).queryByText(/Ruled out/)).not.toBeInTheDocument();
    expect(screen.getByText(/0 labelled\./)).toHaveTextContent("Ruled out 0 of 15 · Not judged 0 of 15");

    const save = screen.getByRole("button", { name: "Save the label for Data Analyst" });
    expect(save).toBeDisabled();
    await user.click(screen.getByLabelText("4 · Good"));
    await user.selectOptions(screen.getByLabelText("3+ years of SQL"), "Yes");
    await user.type(screen.getByLabelText("A note to yourself"), "Close to my work");
    await user.click(save);
    const sent = requests.find((request) => request.method === "PUT");
    // A must-have left unanswered is not sent as an answer.
    expect(await sent?.json()).toEqual({
      fit: 4,
      note: "Close to my work",
      requirements: [{ requirement_id: "r1", verdict: "met" }],
    });
  });

  it("shows a label already given, and lets it be removed", async () => {
    document.cookie = "csrftoken=token";
    const labelled = item({
      label: {
        fit: 2,
        note: "Too junior",
        requirements: [{ requirement_id: "r2", quote: "Dashboards in Power BI", verdict: "partial" }],
        updated_at: "2026-11-29T12:00:00Z",
      },
    });
    const requests = serve({
      "GET /api/labels/sample": () =>
        json(200, sample([labelled], { ruled_out: 1, not_judged: 0, judged: 0 })),
      "DELETE /api/labels/41": () => empty(),
    });
    page();

    expect(await screen.findByText("Labelled")).toBeInTheDocument();
    expect(screen.getByLabelText("2 · Unlikely")).toBeChecked();
    expect(screen.getByLabelText("Dashboards in Power BI")).toHaveValue("partial");
    expect(screen.getByLabelText("A note to yourself")).toHaveValue("Too junior");
    expect(screen.getByText(/1 labelled\./)).toHaveTextContent("Ruled out 1 of 15");

    await userEvent.setup().click(
      screen.getByRole("button", { name: "Remove the label for Data Analyst" }),
    );
    expect(requests.some((request) => request.method === "DELETE")).toBe(true);
  });

  it("says so when there is nothing to label, and gives the guest nothing to press", async () => {
    serve({ "GET /api/labels/sample": () => json(200, sample([])) });
    page(GUEST);
    expect(await screen.findByText(/There is nothing to label yet/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Save/ })).not.toBeInTheDocument();
  });
});
