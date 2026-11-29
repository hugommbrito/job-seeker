import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { ImportPage } from "@/pages/ImportPage";
import { ReviewImportPage } from "@/pages/ReviewImportPage";
import { renderPage } from "@/test/render";
import { json, serve } from "@/test/server";

const STAMP = { created_at: "2026-11-20T15:00:00Z", updated_at: "2026-11-20T15:00:00Z" };

const BANK = [
  {
    id: 7,
    kind: "work",
    title: "Reporting Analyst",
    organisation: "Example Retail Ltd",
    location: "",
    started: "2020",
    ended: "2022-08",
    is_current: false,
    summary: "",
    bullets: [],
    ...STAMP,
  },
];

function bullet(text: string, overrides: Record<string, unknown> = {}) {
  return { text, evidence_level: "hands_on", skills: [], metrics: [], verbatim: true, ...overrides };
}

const PROPOSAL = {
  roles: [
    {
      kind: "work",
      title: "Data Analyst",
      organisation: "Example Corp",
      location: "Toronto, ON",
      started: "2022-09",
      ended: "",
      is_current: true,
      issues: ["dates"],
      bullets: [
        bullet("Built the weekly sales dashboard.", { skills: ["Power BI"] }),
        bullet("Responsible for month-end reporting.", { evidence_level: null }),
        bullet("Architected an enterprise platform.", { verbatim: false }),
      ],
    },
    {
      kind: "work",
      title: "reporting analyst",
      organisation: "Example Retail Ltd",
      location: "",
      started: "2020",
      ended: "2022-08",
      is_current: false,
      issues: [],
      bullets: [bullet("Wrote the monthly margin report.")],
    },
  ],
};

function record(overrides: Record<string, unknown> = {}) {
  return {
    id: 3,
    kind: "cv",
    filename: "cv.pdf",
    status: "proposed",
    error: "",
    created_at: "2026-11-20T15:00:00Z",
    saved_at: null,
    text: "Alex Example\nData Analyst, Example Corp",
    proposal: PROPOSAL,
    ...overrides,
  };
}

function review() {
  renderPage(<ReviewImportPage />, { route: "/experience/import/:id", path: "/experience/import/3" });
}

describe("ReviewImportPage", () => {
  it("saves only what the person kept, with the level they chose", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/experience/imports/3": () => json(200, record()),
      "GET /api/experience/roles": () => json(200, BANK),
      "POST /api/experience/imports/3/save": () => json(200, record({ status: "saved" })),
    });
    const user = userEvent.setup();
    review();

    // What the document does not confirm is said, and what was reworded starts unticked.
    expect(await screen.findByText(/The dates could not be confirmed/)).toBeInTheDocument();
    expect(screen.getByText(/were not found as written/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Keep: Architected an enterprise platform." })).not.toBeChecked();
    // The same job as one already in the bank is offered to it, not duplicated.
    const destinations = screen.getAllByLabelText("Where it goes");
    expect(destinations[0]).toHaveValue("new");
    expect(destinations[1]).toHaveValue("7");

    // A bullet whose wording did not settle the level blocks the save until the person decides.
    const save = screen.getByRole("button", { name: /^Save 3 bullet\(s\) in 2 role\(s\)/ });
    expect(save).toBeDisabled();
    expect(screen.getByText(/Choose how you were involved for 1 bullet\(s\)/)).toBeInTheDocument();
    const levels = screen.getAllByLabelText("How you were involved");
    expect(levels[1]).toHaveValue("");
    await user.selectOptions(levels[1]!, "supervised");
    await user.click(screen.getByRole("button", { name: /^Save 3 bullet\(s\) in 2 role\(s\)/ }));

    const sent = requests.find((request) => request.url.endsWith("/save"));
    expect(await sent?.json()).toEqual({
      items: [
        {
          role: {
            kind: "work",
            title: "Data Analyst",
            organisation: "Example Corp",
            location: "Toronto, ON",
            started: "2022-09",
            ended: "",
            is_current: true,
            summary: "",
          },
          bullets: [
            {
              text: "Built the weekly sales dashboard.",
              evidence_level: "hands_on",
              skills: ["Power BI"],
              metrics: [],
              track_ids: [],
            },
            {
              text: "Responsible for month-end reporting.",
              evidence_level: "supervised",
              skills: [],
              metrics: [],
              track_ids: [],
            },
          ],
        },
        {
          role_id: 7,
          bullets: [
            {
              text: "Wrote the monthly margin report.",
              evidence_level: "hands_on",
              skills: [],
              metrics: [],
              track_ids: [],
            },
          ],
        },
      ],
    });
    expect(await screen.findByTestId("location")).toHaveTextContent("/experience");
  });

  it("drops a role the person unticks", async () => {
    serve({
      "GET /api/experience/imports/3": () => json(200, record()),
      "GET /api/experience/roles": () => json(200, []),
    });
    const user = userEvent.setup();
    review();
    await user.click(await screen.findByRole("checkbox", { name: /Data Analyst/ }));
    expect(screen.getByRole("button", { name: /^Save 1 bullet\(s\) in 1 role\(s\)/ })).toBeEnabled();
  });

  it("says why nothing was proposed and keeps the text within reach", async () => {
    serve({
      "GET /api/experience/imports/3": () =>
        json(200, record({ status: "not_evaluated", error: "unavailable", proposal: null })),
      "GET /api/experience/roles": () => json(200, []),
    });
    review();
    expect(await screen.findByRole("alert")).toHaveTextContent("No model is set up on this server");
    expect(screen.getByRole("button", { name: "Read again" })).toBeInTheDocument();
    expect(screen.getByText(/Data Analyst, Example Corp/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Save/ })).not.toBeInTheDocument();
  });
});

describe("ImportPage", () => {
  it("sends the file as a form and goes to its review", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/experience/imports": () => json(200, []),
      "POST /api/experience/imports": () => json(201, record({ status: "pending", proposal: null })),
    });
    const user = userEvent.setup();
    renderPage(<ImportPage />, { route: "/experience/import", path: "/experience/import" });
    const submit = screen.getByRole("button", { name: "Read it" });
    expect(submit).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("What it is"), "profile_export");
    await user.upload(
      screen.getByLabelText("A PDF or a text file"),
      new File(["%PDF-1.4"], "profile.pdf", { type: "application/pdf" }),
    );
    // One or the other: with a file chosen, the text box is out of play.
    expect(screen.getByLabelText("Or paste its text")).toBeDisabled();
    await user.click(submit);

    const sent = requests.find((request) => request.method === "POST");
    expect(sent!.headers.get("Content-Type")).toMatch(/^multipart\/form-data; boundary=/);
    // Read as text: Node's form parser does not accept the test DOM's File objects.
    const body = await sent!.text();
    expect(body).toMatch(/name="kind"\r\n\r\nprofile_export/);
    expect(body).toContain('name="file"');
    expect(body).not.toContain('name="text"');
    expect(await screen.findByTestId("location")).toHaveTextContent("/experience/import/3");
  });

  it("lists earlier documents with where each stands", async () => {
    serve({
      "GET /api/experience/imports": () =>
        json(200, [
          { id: 3, kind: "cv", filename: "cv.pdf", status: "proposed", error: "", created_at: "2026-11-20T15:00:00Z", saved_at: null },
          { id: 2, kind: "profile_export", filename: "", status: "saved", error: "", created_at: "2026-11-19T15:00:00Z", saved_at: "2026-11-19T16:00:00Z" },
        ]),
    });
    renderPage(<ImportPage />, { route: "/experience/import", path: "/experience/import" });
    const first = (await screen.findByRole("link", { name: "cv.pdf" })).closest("li")!;
    expect(within(first).getByText(/CV · Ready for review/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Pasted text" })).toHaveAttribute("href", "/experience/import/2");
  });
});
