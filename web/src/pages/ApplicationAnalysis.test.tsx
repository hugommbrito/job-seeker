import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ApplicationPage } from "@/pages/ApplicationPage";
import { application, renderPage } from "@/test/render";
import { empty, json, serve } from "@/test/server";

const DETAIL = {
  ...application({ id: 5 }),
  posting_snapshot: { description: "We need SQL." },
  contacts: [],
  documents: [],
  events: [],
};

const TRACKS = [
  {
    id: 7,
    name: "Data analysis",
    target_titles: [],
    summary: "",
    filter_overrides: { workplace_types: null, locations: null, seniority: null },
    active: true,
    created_at: "2026-11-20T15:00:00Z",
  },
];

const READY = {
  status: "ready",
  error: "",
  track_id: 7,
  track_name: "Data analysis",
  language: "en",
  requirements_from: "application",
  requirements: [
    {
      id: "r1",
      quote: "3+ years of <b>SQL</b>",
      importance: "must",
      category: "skill",
      hands_on: true,
      verdict: "met",
      flags: [],
      bullets: [{ id: 3, text: "Wrote the margin report in SQL", evidence_level: "hands_on" }],
    },
    {
      id: "r2",
      quote: "Builds dashboards in Looker",
      importance: "must",
      category: "experience",
      hands_on: true,
      verdict: "missing",
      flags: [],
      bullets: [],
    },
  ],
  coverage_must: 0.5,
  coverage_nice: null,
  gaps: ["r2"],
  unclear: [],
  keywords_matched: ["SQL"],
  keywords_missing: ["Looker"],
  updated_at: "2026-11-30T15:00:00Z",
};

function page() {
  renderPage(<ApplicationPage />, { route: "/applications/:id", path: "/applications/5" });
}

describe("the posting against the bank", () => {
  it("shows coverage, the gaps, the keywords and each requirement's evidence", async () => {
    serve({
      "GET /api/applications/5": () => json(200, DETAIL),
      "GET /api/applications/5/analysis": () => json(200, READY),
      "GET /api/tracks": () => json(200, TRACKS),
    });
    page();
    expect(await screen.findByText("50%")).toBeInTheDocument();
    expect(screen.getByText("1 must-have(s) your bank shows nothing for.")).toBeInTheDocument();
    expect(screen.getByText("Looker")).toBeInTheDocument();
    // The posting's words are text, never markup.
    expect(screen.getByText("3+ years of <b>SQL</b>")).toBeInTheDocument();
    expect(screen.getByText("Hands-on: Wrote the margin report in SQL")).toBeInTheDocument();
    expect(screen.getByText("Missing")).toBeInTheDocument();
  });

  it("asks for an analysis and says it is reading", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/applications/5": () => json(200, DETAIL),
      "GET /api/applications/5/analysis": () => empty(404),
      "GET /api/tracks": () => json(200, TRACKS),
      "POST /api/applications/5/analysis": () =>
        json(202, { ...READY, status: "pending", requirements: [], gaps: [], keywords_matched: [], keywords_missing: [] }),
    });
    const user = userEvent.setup();
    page();
    await user.click(await screen.findByRole("button", { name: "Read the posting against my bank" }));
    const sent = requests.find((request) => request.method === "POST");
    expect(await sent?.json()).toEqual({ track_id: null });
    expect(await screen.findByText("Reading the posting…")).toBeInTheDocument();
  });

  it("says why there is no analysis when the model could not be asked", async () => {
    serve({
      "GET /api/applications/5": () => json(200, DETAIL),
      "GET /api/applications/5/analysis": () =>
        json(200, { ...READY, status: "not_evaluated", error: "unavailable", requirements: [] }),
      "GET /api/tracks": () => json(200, TRACKS),
    });
    page();
    expect(
      await screen.findByText("The model is not set up on this instance yet."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Read it again" })).toBeInTheDocument();
  });
});
