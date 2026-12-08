import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { QuestionsPage } from "@/pages/QuestionsPage";
import { application, GUEST, renderPage } from "@/test/render";
import { json, serve } from "@/test/server";

function question(overrides: Record<string, unknown> = {}) {
  return {
    id: 11,
    position: 0,
    label: "What is your desired annual salary (CAD)?",
    hint: "",
    field_type: "number",
    options: [],
    required: true,
    max_chars: null,
    topic: "salary",
    topic_chosen: false,
    origin: "paste",
    answer: "90000",
    answer_from: "fact",
    note: "From your application facts: CAD, per year.",
    cited: [],
    flags: [],
    problems: [],
    used_at: null,
    drafted: false,
    similar: [],
    ...overrides,
  };
}

const DRAFTED = question({
  id: 12,
  position: 1,
  label: "Tell us about <b>your</b> dashboards.",
  field_type: "paragraph",
  max_chars: 300,
  required: false,
  topic: "experience",
  answer: "I built the Power BI dashboards.",
  answer_from: "writer",
  note: "",
  cited: [{ id: 8, text: "Supervised the contractor who built the Power BI dashboards", evidence_level: "supervised" }],
  flags: [{ sentence: "I built the Power BI dashboards.", problems: ["verb_claims_more"] }],
  drafted: true,
});

const GENDER = question({
  id: 13,
  position: 2,
  label: "Gender",
  field_type: "choice",
  topic: "demographic",
  answer: "",
  answer_from: "",
  note: "Voluntary self-identification: answer it on the form yourself, or decline to.",
});

function form(overrides: Record<string, unknown> = {}) {
  return {
    exists: true,
    language: "en",
    job: "",
    outcome: "",
    dropped: [],
    has_paste: true,
    updated_at: "2026-12-08T15:00:00Z",
    questions: [question(), DRAFTED, GENDER],
    ...overrides,
  };
}

function page(user = undefined as typeof GUEST | undefined) {
  renderPage(<QuestionsPage />, { route: "/applications/:id/questions", path: "/applications/5/questions", user });
}

const DETAIL = () => json(200, application({ id: 5 }));

describe("QuestionsPage", () => {
  it("shows each answer with where it came from, and copies it", async () => {
    serve({ "GET /api/applications/5": DETAIL, "GET /api/applications/5/form": () => json(200, form()) });
    const user = userEvent.setup();
    page();
    // The employer's words are text, never markup.
    expect(await screen.findByText("Tell us about <b>your</b> dashboards.")).toBeInTheDocument();
    expect(screen.getByText("From your application facts: CAD, per year.")).toBeInTheDocument();
    expect(screen.getByText("Drafted from your bullets")).toBeInTheDocument();
    expect(screen.getByText("A verb in it claims more than your involvement in these bullets.")).toBeInTheDocument();
    // Self-identification has no answer box at all.
    expect(screen.getByText(/Voluntary self-identification: answer it on the form yourself/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Answer to question 3")).not.toBeInTheDocument();

    await user.click(screen.getAllByRole("button", { name: "Copy" })[0]!);
    expect(await navigator.clipboard.readText()).toBe("90000");
  });

  it("keeps a flagged answer only once the person stands by it", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/applications/5": DETAIL,
      "GET /api/applications/5/form": () => json(200, form()),
      "POST /api/applications/5/form/questions/12/keep": () =>
        json(201, { id: 3, kind: "other", question: DRAFTED.label, text: DRAFTED.answer, language: "en", updated_at: "" }),
    });
    const user = userEvent.setup();
    page();
    await screen.findByText("Tell us about <b>your</b> dashboards.");
    const keepButtons = screen.getAllByRole("button", { name: "Keep in my answers" });
    // The salary is the person's own fact; the draft is flagged.
    expect(keepButtons[0]).toBeEnabled();
    expect(keepButtons[1]).toBeDisabled();
    await user.click(screen.getByLabelText("I have read what is flagged and stand by this answer as written."));
    await user.click(keepButtons[1]!);
    const sent = requests.find((request) => request.url.endsWith("/keep"));
    expect(await sent?.json()).toEqual({ acknowledged: true });
  });

  it("sends a paste, a question by hand and a draft with its note", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/applications/5": DETAIL,
      "GET /api/applications/5/form": () => json(200, form()),
      "POST /api/applications/5/form/paste": () => json(202, form({ job: "reading" })),
      "POST /api/applications/5/form/questions": () => json(201, form()),
      "POST /api/applications/5/form/draft": () => json(202, form({ job: "drafting" })),
    });
    const user = userEvent.setup();
    page();
    await user.type(await screen.findByLabelText("Paste the form"), "Why us? *");
    await user.click(screen.getByRole("button", { name: "Find the questions" }));
    expect(await screen.findByText("Reading the questions out of your paste…")).toBeInTheDocument();
    const paste = requests.find((request) => request.url.endsWith("/paste"));
    expect(await paste?.json()).toEqual({ text: "Why us? *" });

    await user.type(screen.getByLabelText("Add a question by hand"), "When can you start?");
    await user.click(screen.getByRole("button", { name: "Add the question" }));
    const added = requests.find((request) => request.url.endsWith("/form/questions"));
    expect(await added?.json()).toEqual({
      label: "When can you start?",
      hint: "",
      field_type: "paragraph",
      options: [],
      max_chars: null,
      required: false,
    });

    await user.type(screen.getByLabelText("A note for the writer (optional)"), "shorter");
    await user.click(screen.getByRole("button", { name: "Draft the answers" }));
    const drafted = requests.find((request) => request.url.endsWith("/draft"));
    expect(await drafted?.json()).toEqual({ note: "shorter", language: "en" });
  });

  it("lists what a paste did not hold word for word, without adding it", async () => {
    serve({
      "GET /api/applications/5": DETAIL,
      "GET /api/applications/5/form": () =>
        json(200, form({ dropped: ["Why do you want to leave your current job?"], questions: [] })),
    });
    page();
    expect(await screen.findByText("“Why do you want to leave your current job?”")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add it anyway" })).toBeInTheDocument();
  });

  it("shows the guest the answers without a way to change them", async () => {
    serve({ "GET /api/applications/5": DETAIL, "GET /api/applications/5/form": () => json(200, form()) });
    page(GUEST);
    expect(await screen.findByText("90000")).toBeInTheDocument();
    expect(screen.queryByLabelText("Paste the form")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Draft the answers" })).not.toBeInTheDocument();
  });
});
