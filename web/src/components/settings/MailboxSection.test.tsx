import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { MailboxSection } from "@/components/settings/MailboxSection";
import { renderPage } from "@/test/render";
import { json, serve } from "@/test/server";

const PROVIDERS = [
  { key: "zoho_paid", label: "Zoho Mail, paid organisation", host: "imappro.zoho.com", help: "Turn on IMAP." },
  { key: "gmail", label: "Gmail", host: "imap.gmail.com", help: "Needs 2-Step Verification." },
];

const FAILED = {
  id: 7,
  provider: "gmail",
  address: "person@example.test",
  folders: ["INBOX"],
  status: "failed",
  last_error: "auth_failed",
  error_text: "The server refused the address or the app password.",
  connected_at: null,
  checked_at: "2026-12-01T15:00:00Z",
  backfill_done_at: null,
  suggest_senders: false,
  message_count: 0,
};

describe("email reading", () => {
  it("says what an app password gives away and connects a mailbox", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/mail/setup": () => json(200, { available: true, providers: PROVIDERS }),
      "GET /api/mail/accounts": () => json(200, []),
      "POST /api/mail/accounts": () => json(201, { ...FAILED, status: "connecting", last_error: "", error_text: "" }),
    });
    const user = userEvent.setup();
    renderPage(<MailboxSection />, { route: "/settings", path: "/settings" });
    expect(await screen.findByText(/gives whoever holds it full access to your mailbox/)).toBeInTheDocument();
    expect(screen.getByText(/Server: imappro.zoho.com/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Address"), "person@example.test");
    await user.type(screen.getByLabelText("App password"), "app-password");
    await user.clear(screen.getByLabelText("Folders to read"));
    await user.type(screen.getByLabelText("Folders to read"), "INBOX, Jobs");
    await user.click(screen.getByRole("button", { name: "Connect the mailbox" }));
    const sent = requests.find((request) => request.method === "POST");
    expect(await sent?.json()).toEqual({
      provider: "zoho_paid",
      address: "person@example.test",
      password: "app-password",
      folders: ["INBOX", "Jobs"],
    });
    // Not kept in the page once sent.
    expect(screen.getByLabelText("App password")).toHaveValue("");
  });

  it("shows why a mailbox failed and takes a new password", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/mail/setup": () => json(200, { available: true, providers: PROVIDERS }),
      "GET /api/mail/accounts": () => json(200, [FAILED]),
      "GET /api/mail/senders": () => json(200, []),
      "PATCH /api/mail/accounts/7": () => json(200, { ...FAILED, status: "connecting" }),
    });
    const user = userEvent.setup();
    renderPage(<MailboxSection />, { route: "/settings", path: "/settings" });
    expect(await screen.findByText("The server refused the address or the app password.")).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Change password" }));
    await user.type(screen.getByLabelText("New app password"), "new-password");
    await user.click(screen.getByRole("button", { name: "Save the password" }));
    const sent = requests.find((request) => request.method === "PATCH");
    expect(await sent?.json()).toEqual({ password: "new-password" });
  });

  it("changes the folders of a mailbox that names one the server lacks", async () => {
    document.cookie = "csrftoken=token";
    const missing = {
      ...FAILED,
      folders: ["INBOX", "Inbox translated"],
      last_error: "folder_missing",
      error_text: "A folder to read does not exist in this mailbox.",
    };
    const requests = serve({
      "GET /api/mail/setup": () => json(200, { available: true, providers: PROVIDERS }),
      "GET /api/mail/accounts": () => json(200, [missing]),
      "GET /api/mail/senders": () => json(200, []),
      "PATCH /api/mail/accounts/7": () => json(200, { ...missing, folders: ["INBOX"], status: "connecting" }),
    });
    const user = userEvent.setup();
    renderPage(<MailboxSection />, { route: "/settings", path: "/settings" });
    const account = (await screen.findByText("A folder to read does not exist in this mailbox.")).closest("li");
    if (!account) throw new Error("the mailbox is not listed");
    await user.click(within(account).getByRole("button", { name: "Change folders" }));
    const field = within(account).getByLabelText("Folders to read");
    // Starts from what is read now, so one name can be fixed without retyping the rest.
    expect(field).toHaveValue("INBOX, Inbox translated");
    await user.clear(field);
    await user.type(field, "INBOX");
    await user.click(within(account).getByRole("button", { name: "Save the folders" }));
    const sent = requests.find((request) => request.method === "PATCH");
    expect(await sent?.json()).toEqual({ folders: ["INBOX"] });
  });

  it("says when the server cannot store a mailbox password", async () => {
    serve({
      "GET /api/mail/setup": () => json(200, { available: false, providers: PROVIDERS }),
      "GET /api/mail/accounts": () => json(200, []),
    });
    renderPage(<MailboxSection />, { route: "/settings", path: "/settings" });
    expect(await screen.findByText("Email reading is not set up on this server.")).toBeInTheDocument();
    expect(screen.queryByLabelText("App password")).not.toBeInTheDocument();
  });

  it("suggests senders for you to approve, and asks first", async () => {
    document.cookie = "csrftoken=token";
    const suggestion = {
      id: 3,
      value: "unknown.test",
      status: "suggested",
      added_by_hand: false,
      matched: 2,
      subjects: ["Your application to Analyst"],
      last_seen_at: "2026-12-01T15:00:00Z",
    };
    const requests = serve({
      "GET /api/mail/setup": () => json(200, { available: true, providers: PROVIDERS }),
      "GET /api/mail/accounts": () => json(200, [{ ...FAILED, status: "connected", last_error: "", error_text: "" }]),
      "GET /api/mail/senders": () => json(200, [suggestion]),
      "PATCH /api/mail/senders/3": () => json(200, { ...suggestion, status: "approved" }),
      "PATCH /api/mail/accounts/7": () => json(200, { ...FAILED, suggest_senders: true }),
    });
    const user = userEvent.setup();
    renderPage(<MailboxSection />, { route: "/settings", path: "/settings" });
    expect(await screen.findByText(/such as: “Your application to Analyst”/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Read its mail" }));
    const decided = requests.find((request) => request.method === "PATCH" && request.url.includes("senders"));
    expect(await decided?.json()).toEqual({ status: "approved" });
    await user.click(screen.getByRole("checkbox", { name: /Suggest other senders/ }));
    const opted = requests.find((request) => request.method === "PATCH" && request.url.includes("accounts"));
    expect(await opted?.json()).toEqual({ suggest_senders: true });
  });
});
