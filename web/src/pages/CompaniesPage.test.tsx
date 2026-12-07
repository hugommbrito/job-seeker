import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { CompaniesPage } from "@/pages/CompaniesPage";
import { GUEST, renderPage } from "@/test/render";
import { empty, json, serve } from "@/test/server";

const COMPANY = {
  id: 3,
  name: "Example Corp",
  site: "",
  board_url: "https://job-boards.greenhouse.io/examplecorp",
  tags: ["fintech"],
  ats_type: "greenhouse",
  watched: true,
};

function watch(overrides: Record<string, unknown> = {}) {
  return {
    id: 9,
    company: COMPANY,
    note: "A friend works there",
    origin: "manual",
    focus: "normal",
    tags: [],
    suggested_tags: [],
    suggested_quote: "",
    open_postings: 4,
    last_read_at: "2026-11-29T12:00:00Z",
    last_read_outcome: "ok",
    created_at: "2026-11-20T15:00:00Z",
    ...overrides,
  };
}

function page(user?: typeof GUEST) {
  renderPage(<CompaniesPage />, { route: "/companies", path: "/companies", user });
}

describe("CompaniesPage", () => {
  it("shows what is followed and how each board is doing", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/watchlist": () =>
        json(200, [
          watch(),
          watch({ id: 10, company: { ...COMPANY, id: 4, name: "Broken Inc", tags: [] }, last_read_outcome: "error", note: "" }),
          watch({
            id: 11,
            company: { ...COMPANY, id: 5, name: "New Ltd", tags: [], site: "https://example.net", board_url: "" },
            last_read_at: null,
            last_read_outcome: null,
            note: "",
          }),
        ]),
      "DELETE /api/watchlist/9": () => empty(),
    });
    page();
    expect(await screen.findByText(/4 open posting\(s\) · read/)).toBeInTheDocument();
    // The company's tag, and the filter's button for it.
    expect(screen.getAllByText("fintech")).toHaveLength(2);
    expect(screen.getByText("A friend works there")).toBeInTheDocument();
    expect(screen.getByText(/The last reading failed/)).toBeInTheDocument();
    expect(screen.getByText("Its board has not been read yet.")).toBeInTheDocument();

    // Somewhere to learn about each company: its board's page, and its site when known.
    const careers = screen.getByRole("link", { name: "Careers page of Example Corp" });
    expect(careers).toHaveAttribute("href", "https://job-boards.greenhouse.io/examplecorp");
    expect(careers).toHaveAttribute("target", "_blank");
    expect(careers).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.queryByRole("link", { name: "Website of Example Corp" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Website of New Ltd" })).toHaveAttribute("href", "https://example.net/");
    expect(screen.queryByRole("link", { name: "Careers page of New Ltd" })).not.toBeInTheDocument();

    await userEvent.setup().click(screen.getByRole("button", { name: "Stop following Example Corp" }));
    expect(requests.some((request) => request.method === "DELETE")).toBe(true);
  });

  it("finds a company by name, follows it, and adds one from its board", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/watchlist": () => json(200, []),
      "GET /api/companies": () =>
        json(200, [
          { ...COMPANY, watched: false },
          { ...COMPANY, id: 6, name: "Example Labs", watched: true },
        ]),
      "POST /api/watchlist": () => json(201, watch()),
      "POST /api/companies": () => json(201, watch()),
    });
    const user = userEvent.setup();
    page();
    expect(await screen.findByText("You follow no company yet.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Find a company by name"), "exa");
    await user.click(await screen.findByRole("button", { name: "Follow Example Corp" }));
    const followed = requests.find((r) => r.method === "POST" && r.url.endsWith("/api/watchlist"));
    expect(await followed?.json()).toEqual({ company_id: 3, note: "" });
    // The one already followed offers nothing to press.
    expect(screen.queryByRole("button", { name: "Follow Example Labs" })).not.toBeInTheDocument();

    // Named for the company: beside the board's address, "its name" was read as the board's.
    expect(screen.getByLabelText("The company's name")).toHaveAttribute("placeholder", "As the company writes it");
    await user.type(screen.getByLabelText(/Address of its job board/), "https://jobs.lever.co/exampleretail");
    await user.click(screen.getByRole("button", { name: "Add and follow" }));
    const added = requests.find((r) => r.method === "POST" && r.url.endsWith("/api/companies"));
    expect(await added?.json()).toEqual({ url: "https://jobs.lever.co/exampleretail", name: null, note: "" });
  });

  it("lists what the person added apart from what was followed for them, and filters by tag", async () => {
    serve({
      "GET /api/watchlist": () =>
        json(200, [
          watch({ tags: ["payments"] }),
          watch({ id: 12, origin: "auto", note: "", company: { ...COMPANY, id: 7, name: "Found Corp", tags: [] } }),
          watch({ id: 13, origin: "auto", note: "", company: { ...COMPANY, id: 8, name: "Clinic Co", tags: ["health"] } }),
        ]),
    });
    const user = userEvent.setup();
    page();

    expect(await screen.findByText("Added by you (1)")).toBeInTheDocument();
    expect(screen.getByText("Added automatically (2)")).toBeInTheDocument();
    const filter = screen.getByRole("group", { name: "Show companies tagged" });
    await user.click(within(filter).getByRole("button", { name: "health" }));
    expect(screen.getByText("Added by you (0)")).toBeInTheDocument();
    expect(screen.getByText("Clinic Co")).toBeInTheDocument();
    expect(screen.queryByText("Found Corp")).not.toBeInTheDocument();
    await user.click(within(filter).getByRole("button", { name: "No tags" }));
    expect(screen.getByText("Found Corp")).toBeInTheDocument();
    expect(screen.queryByText("Example Corp")).not.toBeInTheDocument();
  });

  it("sets the focus, edits the tags and settles a suggestion", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/watchlist": () =>
        json(200, [
          watch({ tags: ["payments"], suggested_tags: ["fintech", "lending"], suggested_quote: "cards for small shops" }),
        ]),
      "PATCH /api/watchlist/9": () => json(200, watch()),
    });
    const user = userEvent.setup();
    page();

    const focus = await screen.findByRole("group", { name: "Focus on Example Corp" });
    expect(within(focus).getByRole("button", { name: "Normal" })).toHaveAttribute("aria-pressed", "true");
    await user.click(within(focus).getByRole("button", { name: "More" }));
    const bodies = async () =>
      Promise.all(requests.filter((r) => r.method === "PATCH").map((r) => r.clone().json()));
    expect(await bodies()).toEqual([{ focus: "more" }]);

    // The words the suggestion rests on are shown as text, and accepting adds to the person's own.
    expect(screen.getByText(/From its postings: “cards for small shops”/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Accept" }));
    expect((await bodies())[1]).toEqual({ tags: ["payments", "fintech", "lending"] });

    await user.click(screen.getByRole("button", { name: "Edit tags" }));
    const input = screen.getByLabelText("Tags for Example Corp");
    await user.clear(input);
    await user.type(input, "payments, retail");
    await user.click(screen.getByRole("button", { name: "Save tags" }));
    expect((await bodies())[2]).toEqual({ tags: ["payments", "retail"] });
  });

  it("explains to the guest why there is nothing to follow", async () => {
    serve({ "GET /api/watchlist": () => json(200, []) });
    page(GUEST);
    expect(await screen.findByText(/The demo follows no company/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Find a company by name")).not.toBeInTheDocument();
  });
});
