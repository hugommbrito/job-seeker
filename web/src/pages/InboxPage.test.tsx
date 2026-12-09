import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { InboxPage } from "@/pages/InboxPage";
import { ProposalPage } from "@/pages/ProposalPage";
import { application, GUEST, renderPage } from "@/test/render";
import { json, serve } from "@/test/server";

const APPLIED = { id: 4, company_name: "Example Corp", role_title: "Data Analyst", stage: "applied", outcome: "" };

function proposal(overrides: Record<string, unknown> = {}) {
  return {
    id: 9,
    status: "pending",
    created_at: "2026-12-01T15:00:00Z",
    decided_at: null,
    message: {
      id: 3,
      from_address: "no-reply@ashbyhq.com",
      from_name: "Example Corp Hiring",
      subject: "Interview for Data Analyst",
      sent_at: "2026-11-30T15:00:00Z",
      admitted_because: "ats",
      too_large: false,
      authentication: { by: "mx.example.test", dkim: "pass", spf: "pass", dmarc: "pass" },
    },
    reading: {
      status: "read",
      not_evaluated: "",
      kind: "interview_invite",
      kind_label: "Interview invitation",
      kind_quote: "We would like to invite you to an interview",
      company: "Example Corp",
      company_quote: "Example Corp",
      role: "Data Analyst",
      role_quote: "the Data Analyst role",
      dates: [
        { date: "2026-12-08", time: "14:00", timezone: "ET", what: "interview", quote: "December 8 at 14:00 ET" },
      ],
      confidence: "high",
      issues: [],
    },
    link: "matched",
    application: APPLIED,
    candidates: [{ application: APPLIED, score: 1, why: ["company", "role"] }],
    target_stage: "interviews",
    target_outcome: "",
    change: { stage: "interviews" },
    result: {},
    ...overrides,
  };
}

const DETAIL = { ...proposal(), text: "<b>Hello</b>\nWe would like to invite you to an interview.", truncated: false };

describe("the inbox", () => {
  it("lists what each email would change, with the provider's check", async () => {
    serve({
      "GET /api/mail/proposals": () => json(200, [proposal()]),
      "GET /api/mail/counts": () => json(200, { pending: 1, unread: 2 }),
    });
    renderPage(<InboxPage />, { route: "/inbox", path: "/inbox" });
    expect(await screen.findByText("Interview invitation: Example Corp")).toBeInTheDocument();
    expect(screen.getByText("DKIM and DMARC pass")).toBeInTheDocument();
    expect(screen.getByText("About Example Corp, Data Analyst. Move it to Interviews.")).toBeInTheDocument();
    expect(screen.getByText("2 more emails are waiting to be read.")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Waiting for you (1)" })).toHaveAttribute("aria-selected", "true");
  });

  it("names the suggested move in a chip, neutral when the application is already there", async () => {
    serve({
      "GET /api/mail/proposals": () =>
        json(200, [
          proposal({ id: 9, target_stage: "", target_outcome: "rejected", change: { outcome: "rejected" } }),
          proposal({ id: 10, target_stage: "confirmed", change: {} }),
        ]),
      "GET /api/mail/counts": () => json(200, { pending: 2, unread: 0 }),
    });
    renderPage(<InboxPage />, { route: "/inbox", path: "/inbox" });
    const moving = await screen.findByTitle("Suggested move");
    expect(moving).toHaveTextContent("Suggested move: Rejected");
    expect(moving).toHaveClass("text-destructive");
    const inert = screen.getByTitle("Suggested, but the application is already there");
    expect(inert).toHaveTextContent("Suggested move: Confirmed");
    expect(inert).toHaveClass("text-secondary-foreground");
  });
});

describe("moving through the inbox", () => {
  it("keeps the list in the address and opens an email within it", async () => {
    serve({
      "GET /api/mail/proposals": (request) =>
        json(200, new URL(request.url).searchParams.get("status") === "approved"
          ? [proposal({ id: 7, status: "approved" })]
          : [proposal()]),
      "GET /api/mail/counts": () => json(200, { pending: 1, unread: 0 }),
    });
    const user = userEvent.setup();
    renderPage(<InboxPage />, { route: "/inbox", path: "/inbox" });
    expect(await screen.findByRole("link", { name: /Interview invitation/ })).toHaveAttribute("href", "/inbox/9");
    await user.click(screen.getByRole("tab", { name: "Approved" }));
    expect(screen.getByTestId("location")).toHaveTextContent("/inbox?status=approved");
    expect(await screen.findByRole("link", { name: /Interview invitation/ })).toHaveAttribute(
      "href",
      "/inbox/7?status=approved",
    );
  });

  it("steps to the emails before and after in the list it came from", async () => {
    const list = [proposal({ id: 8 }), proposal({ id: 9 }), proposal({ id: 10 })];
    serve({
      "GET /api/mail/proposals/9": () => json(200, DETAIL),
      "GET /api/mail/proposals": () => json(200, list),
      "GET /api/applications": () => json(200, []),
    });
    renderPage(<ProposalPage />, { route: "/inbox/:id", path: "/inbox/9" });
    const pager = await screen.findByRole("navigation", { name: "Emails in this list" });
    expect(pager).toHaveTextContent("2 of 3");
    expect(screen.getByRole("link", { name: "Previous email" })).toHaveAttribute("href", "/inbox/8");
    expect(screen.getByRole("link", { name: "Next email" })).toHaveAttribute("href", "/inbox/10");
    expect(screen.getByRole("link", { name: "Back to the inbox" })).toHaveAttribute("href", "/inbox");
  });

  it("goes on to the next email once one is approved, saying what was done", async () => {
    document.cookie = "csrftoken=token";
    const next = { ...DETAIL, id: 10, reading: { ...DETAIL.reading, company: "Other Corp" } };
    serve({
      "GET /api/mail/proposals/9": () => json(200, DETAIL),
      "GET /api/mail/proposals/10": () => json(200, next),
      "GET /api/mail/proposals": () => json(200, [proposal({ id: 9 }), proposal({ id: 10 })]),
      "GET /api/applications": () => json(200, [application({ id: 4, stage: "applied" })]),
      "POST /api/mail/proposals/9/approve": () =>
        json(200, { ...proposal(), status: "approved", result: { application_id: 4 } }),
    });
    const user = userEvent.setup();
    renderPage(<ProposalPage />, { route: "/inbox/:id", path: "/inbox/9" });
    await screen.findByRole("navigation", { name: "Emails in this list" });
    await user.click(screen.getByRole("button", { name: "Approve" }));

    expect(await screen.findByText("Interview invitation: Other Corp")).toBeInTheDocument();
    expect(screen.getByTestId("location")).toHaveTextContent(/^\/inbox\/10$/);
    expect(screen.getByText("Approved: Interview invitation: Example Corp.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the card" })).toHaveAttribute("href", "/applications/4");
  });

  it("goes back one when the last email in the list is dismissed", async () => {
    document.cookie = "csrftoken=token";
    serve({
      "GET /api/mail/proposals/9": () => json(200, DETAIL),
      "GET /api/mail/proposals/8": () => json(200, { ...DETAIL, id: 8 }),
      "GET /api/mail/proposals": () => json(200, [proposal({ id: 8 }), proposal({ id: 9 })]),
      "GET /api/applications": () => json(200, []),
      "POST /api/mail/proposals/9/dismiss": () => json(200, { ...proposal(), status: "dismissed" }),
    });
    const user = userEvent.setup();
    renderPage(<ProposalPage />, { route: "/inbox/:id", path: "/inbox/9" });
    await screen.findByRole("navigation", { name: "Emails in this list" });
    await user.click(screen.getByRole("button", { name: "Dismiss" }));

    expect(await screen.findByText("Dismissed: Interview invitation: Example Corp.")).toBeInTheDocument();
    expect(screen.getByTestId("location")).toHaveTextContent(/^\/inbox\/8$/);
    expect(screen.queryByRole("link", { name: "Open the card" })).not.toBeInTheDocument();
  });

  it("stays on the email with its outcome when it was the last one waiting", async () => {
    document.cookie = "csrftoken=token";
    let detail: Record<string, unknown> = DETAIL;
    serve({
      "GET /api/mail/proposals/9": () => json(200, detail),
      "GET /api/mail/proposals": () => json(200, detail.status === "pending" ? [proposal()] : []),
      "GET /api/applications": () => json(200, [application({ id: 4, stage: "applied" })]),
      "POST /api/mail/proposals/9/approve": () => {
        detail = { ...DETAIL, status: "approved", result: { application_id: 4 } };
        return json(200, detail);
      },
    });
    const user = userEvent.setup();
    renderPage(<ProposalPage />, { route: "/inbox/:id", path: "/inbox/9" });
    expect(await screen.findByRole("navigation", { name: "Emails in this list" })).toHaveTextContent("1 of 1");
    await user.click(screen.getByRole("button", { name: "Approve" }));

    expect(await screen.findByText(/^Approved\./)).toBeInTheDocument();
    expect(screen.getByTestId("location")).toHaveTextContent(/^\/inbox\/9$/);
    expect(screen.queryByRole("navigation", { name: "Emails in this list" })).not.toBeInTheDocument();
  });
});

describe("one email", () => {
  it("shows the email as text and records an interview date only when you give one", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/mail/proposals/9": () => json(200, DETAIL),
      "GET /api/mail/proposals": () => json(200, [proposal()]),
      "GET /api/applications": () => json(200, [application({ id: 4, stage: "applied" })]),
      "POST /api/mail/proposals/9/approve": () =>
        json(200, { ...proposal(), status: "approved", result: { application_id: 4 } }),
    });
    const user = userEvent.setup();
    renderPage(<ProposalPage />, { route: "/inbox/:id", path: "/inbox/9" });
    // The email's markup is shown as characters, never rendered.
    expect(await screen.findByText(/<b>Hello<\/b>/)).toBeInTheDocument();
    expect(screen.getByText("“December 8 at 14:00 ET”")).toBeInTheDocument();
    expect(screen.getByLabelText("Interview date, if you have one")).toHaveValue("");
    expect(screen.getByRole("checkbox", { name: "Move it to Interviews" })).toBeChecked();
    await user.click(screen.getByRole("button", { name: /^Use / }));
    await user.click(screen.getByRole("button", { name: "Approve" }));
    const sent = requests.find((request) => request.method === "POST");
    expect(await sent?.json()).toEqual({
      application_id: 4,
      create: false,
      apply_change: true,
      interview_on: "2026-12-08",
      company_name: "",
      role_title: "",
    });
  });

  it("asks you to pick when several applications fit", async () => {
    const other = { ...APPLIED, id: 5, role_title: "Senior Data Analyst" };
    serve({
      "GET /api/mail/proposals/9": () =>
        json(200, {
          ...DETAIL,
          link: "ambiguous",
          application: null,
          change: {},
          candidates: [
            { application: APPLIED, score: 0.8, why: ["company"] },
            { application: other, score: 0.78, why: ["company"] },
          ],
        }),
      "GET /api/applications": () => json(200, []),
    });
    const user = userEvent.setup();
    renderPage(<ProposalPage />, { route: "/inbox/:id", path: "/inbox/9" });
    expect(await screen.findByText("Several applications fit: pick one")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: /Senior Data Analyst/ }));
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
  });

  it("lets the guest read and not decide", async () => {
    serve({
      "GET /api/mail/proposals/9": () => json(200, DETAIL),
      "GET /api/applications": () => json(200, []),
    });
    renderPage(<ProposalPage />, { route: "/inbox/:id", path: "/inbox/9", user: GUEST });
    expect(await screen.findByText(/<b>Hello<\/b>/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });
});
