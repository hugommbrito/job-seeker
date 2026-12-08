import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { CvBuildPage } from "@/pages/CvBuildPage";
import { renderPage } from "@/test/render";
import { json, serve } from "@/test/server";

const HEADER = {
  name: "Sam Placeholder",
  headline: "Data analyst",
  location: "Toronto, ON",
  email: "sam@example.org",
  phone: "",
  links: [],
  languages: ["English (native)"],
  summary: "",
};

const FAITHFUL = {
  id: 41,
  role_id: 3,
  role: "Analyst, Example Retail Ltd",
  sources: [{ id: 7, text: "Wrote the monthly margin report in SQL", evidence_level: "hands_on" }],
  evidence_level: "hands_on",
  proposed: "Wrote the monthly margin report in SQL and Excel",
  problems: [],
  requirement_ids: ["r1"],
  decision: "pending",
  diff: [
    { op: "same", text: "Wrote the monthly margin report in SQL" },
    { op: "added", text: "and Excel" },
  ],
  may_rewrite: true,
  priority: 0,
  dropped: false,
};

const CLAIMED = {
  ...FAITHFUL,
  id: 42,
  sources: [
    {
      id: 8,
      text: "Supervised the contractor who built the <b>Power BI</b> dashboards",
      evidence_level: "supervised",
    },
  ],
  evidence_level: "supervised",
  proposed: "Built the Power BI dashboards",
  problems: ["verb_claims_more"],
  diff: [{ op: "added", text: "Built the Power BI dashboards" }],
  may_rewrite: false,
  priority: 1,
};

const NO_SUMMARY = {
  proposed: "",
  sentences: [],
  problems: [],
  decision: "original",
  diff: [],
  may_rewrite: false,
};

const PROPOSED_SUMMARY = {
  proposed: "Data analyst who wrote the monthly margin report in SQL.",
  sentences: [
    {
      text: "Data analyst who wrote the monthly margin report in SQL.",
      sources: [FAITHFUL.sources[0]],
    },
  ],
  problems: [],
  decision: "pending",
  diff: [
    { op: "same", text: "Data analyst" },
    { op: "removed", text: "at home in SQL." },
    { op: "added", text: "who wrote the monthly margin report in SQL." },
  ],
  may_rewrite: true,
};

const SKILLS = [
  { name: "SQL", chosen: true, on_kept_line: true },
  { name: "Excel", chosen: true, on_kept_line: true },
  { name: "Power BI", chosen: false, on_kept_line: true },
];

const BUILD = {
  id: 9,
  status: "review",
  language: "en-CA",
  track_name: "Data analysis",
  undecided: 2,
  pages: null,
  document_id: null,
  created_at: "2026-11-30T15:00:00Z",
  finalised_at: null,
  header: HEADER,
  rewrite_outcome: "",
  render_problems: [],
  summary: NO_SUMMARY,
  skills: SKILLS,
  lines: [FAITHFUL, CLAIMED],
};

function page() {
  renderPage(<CvBuildPage />, { route: "/applications/:id/cv/:buildId", path: "/applications/5/cv/9" });
}

describe("CvBuildPage", () => {
  it("shows each line's diff and refuses the rewrite code found a problem with", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/applications/5/cv-builds/9": () => json(200, BUILD),
      "PUT /api/applications/5/cv-builds/9/lines/42": () =>
        json(200, { ...BUILD, undecided: 1, lines: [FAITHFUL, { ...CLAIMED, decision: "original" }] }),
    });
    const user = userEvent.setup();
    page();
    expect(await screen.findByText("Tailored CV")).toBeInTheDocument();
    expect(screen.getByText("and Excel")).toBeInTheDocument();
    expect(
      screen.getByText("A verb in it claims more than your involvement in these bullets."),
    ).toBeInTheDocument();
    // The person's own words are text, never markup.
    expect(
      screen.getByText("Your words: Supervised the contractor who built the <b>Power BI</b> dashboards"),
    ).toBeInTheDocument();

    const [faithful, claimed] = screen.getAllByRole("group", { name: "Your choice" });
    expect(within(faithful!).getByRole("button", { name: "Use the rewrite" })).toBeEnabled();
    expect(within(claimed!).getByRole("button", { name: "Use the rewrite" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Make the PDF" })).toBeDisabled();
    expect(screen.getByText("2 line(s) to decide first.")).toBeInTheDocument();

    await user.click(within(claimed!).getByRole("button", { name: "Keep my words" }));
    const sent = requests.find((request) => request.method === "PUT");
    expect(await sent?.json()).toEqual({ decision: "original" });
    expect(await screen.findByText("1 line(s) to decide first.")).toBeInTheDocument();
  });

  it("makes the PDF once every line is decided", async () => {
    document.cookie = "csrftoken=token";
    const decided = {
      ...BUILD,
      undecided: 0,
      lines: [
        { ...FAITHFUL, decision: "rewrite" },
        { ...CLAIMED, decision: "original" },
      ],
    };
    const requests = serve({
      "GET /api/applications/5/cv-builds/9": () => json(200, decided),
      "POST /api/applications/5/cv-builds/9/render": () => json(202, { ...decided, status: "rendering" }),
    });
    const user = userEvent.setup();
    page();
    await user.click(await screen.findByRole("button", { name: "Make the PDF" }));
    expect(requests.some((request) => request.method === "POST")).toBe(true);
    expect(await screen.findByText("Making the PDF and checking it…")).toBeInTheDocument();
  });

  it("links the filed PDF and names the lines left out to fit", async () => {
    serve({
      "GET /api/applications/5/cv-builds/9": () =>
        json(200, {
          ...BUILD,
          status: "final",
          undecided: 0,
          pages: 2,
          document_id: 31,
          lines: [
            { ...FAITHFUL, decision: "rewrite" },
            { ...CLAIMED, decision: "original", dropped: true },
          ],
        }),
    });
    page();
    expect(await screen.findByRole("link", { name: "Download the PDF" })).toHaveAttribute(
      "href",
      "/api/applications/5/documents/31",
    );
    expect(screen.getByText("Left out to fit two pages")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Make the PDF" })).not.toBeInTheDocument();
  });

  it("says why every line is in the person's words and why a PDF was not made", async () => {
    serve({
      "GET /api/applications/5/cv-builds/9": () =>
        json(200, {
          ...BUILD,
          rewrite_outcome: "unavailable",
          render_problems: ["marital_status"],
          lines: [{ ...FAITHFUL, proposed: "", diff: [], may_rewrite: false }],
        }),
    });
    page();
    expect(
      await screen.findByText(
        "The model is not set up on this instance, so every line and the summary are in your own words.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("The header or summary gives a marital status, which a Canadian CV leaves out."),
    ).toBeInTheDocument();
    expect(screen.getByText("No rewrite proposed.")).toBeInTheDocument();
  });

  it("shows the writer's summary against the person's own and saves the choice", async () => {
    document.cookie = "csrftoken=token";
    const withSummary = {
      ...BUILD,
      undecided: 3,
      header: { ...HEADER, summary: "Data analyst at home in SQL." },
      summary: PROPOSED_SUMMARY,
    };
    const requests = serve({
      "GET /api/applications/5/cv-builds/9": () => json(200, withSummary),
      "PUT /api/applications/5/cv-builds/9/summary": () =>
        json(200, { ...withSummary, undecided: 2, summary: { ...PROPOSED_SUMMARY, decision: "rewrite" } }),
    });
    const user = userEvent.setup();
    page();
    expect(await screen.findByText("Your words: Data analyst at home in SQL.")).toBeInTheDocument();
    expect(screen.getByText("who wrote the monthly margin report in SQL.")).toBeInTheDocument();
    expect(screen.getByText("Rests on 1 of your bullets")).toBeInTheDocument();
    expect(screen.getByText("The summary and 2 line(s) to decide first.")).toBeInTheDocument();

    // The summary's choices come first, above the lines'.
    const [summary] = screen.getAllByRole("group", { name: "Your choice" });
    await user.click(within(summary!).getByRole("button", { name: "Use the rewrite" }));
    const sent = requests.find((request) => request.url.endsWith("/summary"));
    expect(await sent?.json()).toEqual({ decision: "rewrite" });
    expect(await screen.findByText("2 line(s) to decide first.")).toBeInTheDocument();
  });

  it("refuses a summary code found a problem with, and offers no words the person has not written", async () => {
    serve({
      "GET /api/applications/5/cv-builds/9": () =>
        json(200, {
          ...BUILD,
          undecided: 3,
          summary: { ...PROPOSED_SUMMARY, problems: ["verb_claims_more"], may_rewrite: false },
        }),
    });
    page();
    expect(
      await screen.findByText("A verb in it claims more than your involvement in the bullets it rests on."),
    ).toBeInTheDocument();
    expect(screen.getByText("You have no summary of your own; Adjust for this CV adds one.")).toBeInTheDocument();
    const [summary] = screen.getAllByRole("group", { name: "Your choice" });
    expect(within(summary!).getByRole("button", { name: "Use the rewrite" })).toBeDisabled();
    expect(within(summary!).queryByRole("button", { name: "Keep my words" })).not.toBeInTheDocument();
    expect(within(summary!).getByRole("button", { name: "Leave out" })).toBeEnabled();
  });

  it("removes a skill from the line and adds one from the bullets", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/applications/5/cv-builds/9": () => json(200, BUILD),
      "PATCH /api/applications/5/cv-builds/9": () =>
        json(200, {
          ...BUILD,
          skills: [
            { name: "SQL", chosen: true, on_kept_line: true },
            { name: "Excel", chosen: false, on_kept_line: true },
            { name: "Power BI", chosen: false, on_kept_line: true },
          ],
        }),
    });
    const user = userEvent.setup();
    page();
    const line = await screen.findByRole("list", { name: "On the skills line" });
    await user.click(within(line).getByRole("button", { name: "Remove Excel" }));
    const removed = requests.find((request) => request.method === "PATCH");
    expect(await removed?.json()).toEqual({ skills: ["SQL"] });

    const others = await screen.findByRole("list", { name: "Also on your bullets" });
    await user.click(within(others).getByRole("button", { name: "Add Power BI" }));
    const added = requests.filter((request) => request.method === "PATCH")[1];
    expect(await added?.json()).toEqual({ skills: ["SQL", "Power BI"] });
  });

  it("strikes through a skill only on lines left out", async () => {
    serve({
      "GET /api/applications/5/cv-builds/9": () =>
        json(200, {
          ...BUILD,
          status: "final",
          undecided: 0,
          document_id: 31,
          skills: [
            { name: "SQL", chosen: true, on_kept_line: true },
            { name: "Power BI", chosen: true, on_kept_line: false },
          ],
        }),
    });
    page();
    expect(await screen.findByText("Power BI", { selector: "[data-slot=badge]" })).toHaveClass("line-through");
    expect(screen.getByText("A skill struck through is only on lines you left out, so the PDF will not list it.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove SQL" })).not.toBeInTheDocument();
  });
});
