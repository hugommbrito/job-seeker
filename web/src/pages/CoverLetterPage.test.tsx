import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { CoverLetterPage } from "@/pages/CoverLetterPage";
import { renderPage } from "@/test/render";
import { json, serve } from "@/test/server";

const LETTER = {
  id: 4,
  status: "review",
  language: "en-CA",
  flagged: 1,
  pages: null,
  document_id: null,
  created_at: "2026-11-30T15:00:00Z",
  finalised_at: null,
  header: { name: "Sam Placeholder", headline: "", location: "", email: "", phone: "", links: [], languages: [], summary: "" },
  body: "I would like to join Example Corp.\n\nI built the <b>Power BI</b> dashboards.",
  flags: [{ sentence: "I built the <b>Power BI</b> dashboards.", problems: ["verb_claims_more"] }],
  outcome: "",
  render_problems: [],
  sources: [
    { id: 8, text: "Supervised the contractor who built the Power BI dashboards", evidence_level: "supervised" },
  ],
};

function page() {
  renderPage(<CoverLetterPage />, {
    route: "/applications/:id/letters/:letterId",
    path: "/applications/5/letters/4",
  });
}

describe("CoverLetterPage", () => {
  it("names each flagged sentence and waits for the person to stand by it", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/applications/5/cover-letters/4": () => json(200, LETTER),
      "POST /api/applications/5/cover-letters/4/render": () => json(202, { ...LETTER, status: "rendering" }),
    });
    const user = userEvent.setup();
    page();
    // The draft's words are text, never markup.
    expect(await screen.findByText("“I built the <b>Power BI</b> dashboards.”")).toBeInTheDocument();
    expect(
      screen.getByText("A verb in it claims more than your involvement in these bullets."),
    ).toBeInTheDocument();
    const make = screen.getByRole("button", { name: "Make the PDF" });
    expect(make).toBeDisabled();
    await user.click(screen.getByLabelText("I have read each flagged sentence and stand by it as written."));
    expect(make).toBeEnabled();
    await user.click(make);
    const sent = requests.find((request) => request.method === "POST");
    expect(await sent?.json()).toEqual({ acknowledged: true });
  });

  it("checks an edit again before a PDF can be made", async () => {
    document.cookie = "csrftoken=token";
    const fixed = "I would like to join Example Corp.\n\nI supervised the dashboards.";
    const requests = serve({
      "GET /api/applications/5/cover-letters/4": () => json(200, LETTER),
      "PATCH /api/applications/5/cover-letters/4": () => json(200, { ...LETTER, body: fixed, flags: [], flagged: 0 }),
    });
    const user = userEvent.setup();
    page();
    const body = await screen.findByLabelText("The letter, between the greeting and the sign-off");
    await user.clear(body);
    await user.type(body, "I supervised the dashboards.");
    expect(screen.getByRole("button", { name: "Make the PDF" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Save and check again" }));
    expect(requests.some((request) => request.method === "PATCH")).toBe(true);
    expect(await screen.findByRole("button", { name: "Make the PDF" })).toBeEnabled();
    expect(screen.queryByText("Sentences to look at")).not.toBeInTheDocument();
  });
});
