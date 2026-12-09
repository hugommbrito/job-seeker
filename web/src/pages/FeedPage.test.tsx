import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { FeedPage } from "@/pages/FeedPage";
import { GUEST, renderPage } from "@/test/render";
import { empty, json, serve } from "@/test/server";

function posting(overrides: Record<string, unknown> = {}) {
  return {
    id: 7,
    title: "Data Analyst",
    company_name: "Example Corp",
    location_text: "Toronto, ON",
    workplace_type: "hybrid",
    employment_type: "full_time",
    url: "https://boards.greenhouse.io/examplecorp/jobs/1",
    source: "greenhouse",
    is_snippet: false,
    salary_min: "80000.00",
    salary_max: "95000.00",
    salary_currency: "CAD",
    salary_period: "year",
    salary_origin: "structured",
    published_at: null,
    first_seen_at: "2026-11-28T15:00:00Z",
    ...overrides,
  };
}

function item(overrides: Record<string, unknown> = {}) {
  return {
    id: 41,
    posting: posting(),
    stage: "judged",
    score: 71.4,
    breakdown: { mustHaveCoverage: 45.2, ghostRisk: 26.2 },
    components: { mustHaveCoverage: 0.75, ghostRisk: 1, salaryFit: null },
    similarity: 0.61,
    track: "Data analysis",
    eliminated: false,
    eliminations: [],
    reviews: [{ field: "seniority", reason: "the title names no level" }],
    not_evaluated: "",
    requirements: [
      { id: "r1", quote: "SQL for reporting", importance: "must", verdict: "met", bullet_ids: [3], flags: [] },
      {
        id: "r2",
        quote: "Hands-on experience building dashboards",
        importance: "must",
        verdict: "partial",
        bullet_ids: [4],
        flags: ["evidence_level"],
      },
      { id: "r3", quote: "French is an asset", importance: "nice", verdict: "missing", bullet_ids: [], flags: [] },
    ],
    seniority: "match",
    role: "same",
    role_quote: "Data Analyst",
    risks: ["Asks for French, which is not in the evidence."],
    dismissed_at: null,
    dismissed_reason: "",
    application_id: null,
    judged_at: "2026-11-29T12:00:00Z",
    ...overrides,
  };
}

function feed(items: unknown[], counts: Record<string, number | null> = {}) {
  return { ranked: 1, waiting: 1, ruled_out: 1, queued: 0, per_day: 20, snippets: 0, ...counts, items };
}

const QUIET = {
  "GET /api/reviews": () => json(200, []),
  "GET /api/hidden-companies": () => json(200, []),
};

function page(user?: typeof GUEST) {
  renderPage(<FeedPage />, { route: "/feed", path: "/feed", user });
}

describe("FeedPage", () => {
  it("leaves the commute out of a remote job's breakdown, and keeps it for a local one", async () => {
    const parts = { mustHaveCoverage: 0.75, commuteDistance: null, officeTransit: null };
    serve({
      ...QUIET,
      "GET /api/feed": () =>
        json(200, feed([item({ posting: posting({ workplace_type: "remote" }), components: parts })])),
    });
    const user = userEvent.setup();
    page();
    await user.click(await screen.findByRole("button", { name: "Why it is here" }));
    const table = screen.getByRole("table", { name: "Where the score comes from" });
    expect(within(table).getAllByRole("row")).toHaveLength(1);
    expect(within(table).queryByText("Distance from home")).not.toBeInTheDocument();
  });

  it("says a local job's commute had nothing to go on", async () => {
    const parts = { mustHaveCoverage: 0.75, commuteDistance: null };
    serve({ ...QUIET, "GET /api/feed": () => json(200, feed([item({ components: parts })])) });
    const user = userEvent.setup();
    page();
    await user.click(await screen.findByRole("button", { name: "Why it is here" }));
    const table = screen.getByRole("table", { name: "Where the score comes from" });
    expect(within(table).getByText("Distance from home")).toBeInTheDocument();
  });

  it("opens a score into its parts, the verdicts and the posting's text", async () => {
    serve({
      ...QUIET,
      "GET /api/feed": () => json(200, feed([item()])),
      "GET /api/feed/41": () => json(200, { ...item(), description_text: "We need SQL.\nAnd dashboards." }),
    });
    const user = userEvent.setup();
    page();

    expect(await screen.findByLabelText("Score 71 out of 100")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Data Analyst" })).toHaveAttribute(
      "href",
      "https://boards.greenhouse.io/examplecorp/jobs/1",
    );
    expect(screen.getByText("Example Corp · Toronto, ON · Hybrid")).toBeInTheDocument();
    expect(screen.getByText("CAD 80,000 to 95,000 a year")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Ranked (1)" })).toHaveAttribute("aria-selected", "true");

    await user.click(screen.getByRole("button", { name: "Why it is here" }));
    const parts = screen.getByRole("table", { name: "Where the score comes from" });
    const rows = within(parts).getAllByRole("row");
    // The biggest part first; one with nothing to go on gave no points and says so.
    expect(rows[0]).toHaveTextContent("Must-have requirements you meet75%45.2 pts");
    expect(rows[2]).toHaveTextContent("Salary against your targetnothing to go on—");
    expect(screen.getByText("Hands-on experience building dashboards")).toBeInTheDocument();
    expect(screen.getByText("Partly")).toBeInTheDocument();
    expect(screen.getByText(/Your evidence here is of leading or overseeing/)).toBeInTheDocument();
    expect(screen.getByText("nice to have")).toBeInTheDocument();
    expect(screen.getByText("Asks for French, which is not in the evidence.")).toBeInTheDocument();
    expect(screen.getByText("seniority: the title names no level")).toBeInTheDocument();
    expect(await screen.findByText(/We need SQL\./)).toBeInTheDocument();
  });

  it("numbers the postings waiting in line and says when their turn comes", async () => {
    const waiting = (id: number, place: number | null, similarity: number) =>
      item({
        id,
        stage: "embedded",
        score: null,
        breakdown: {},
        components: {},
        requirements: [],
        risks: [],
        reviews: [],
        similarity,
        queue_position: place,
        posting: posting({ id, title: `Posting ${id}` }),
      });
    serve({
      ...QUIET,
      "GET /api/feed": (request) => {
        const view = new URL(request.url).searchParams.get("view");
        return json(
          200,
          view === "waiting"
            ? feed([waiting(1, 1, 0.61), waiting(2, 45, 0.48)], { waiting: 120, queued: 100, snippets: 20 })
            : feed([]),
        );
      },
    });
    const user = userEvent.setup();
    page();

    await user.click(await screen.findByRole("tab", { name: /Not judged yet/ }));
    expect(await screen.findByText(/100 in line to be judged, closest to your tracks first\. 20 are judged a day/)).toBeInTheDocument();
    expect(screen.getByText(/20 came from a saved search with only their first lines/)).toBeInTheDocument();
    expect(screen.getByText("The first 2 are listed.")).toBeInTheDocument();
    expect(screen.getByText("Number 1 in line to be judged: about a day away, at 20 a day.")).toBeInTheDocument();
    expect(screen.getByText("Number 45 in line to be judged: about 3 days away, at 20 a day.")).toBeInTheDocument();
    expect(screen.getByText("Closeness 0.61")).toBeInTheDocument();
  });

  it("says why a posting was ruled out and why another is not judged yet", async () => {
    const waiting = item({
      id: 42,
      stage: "embedded",
      score: null,
      breakdown: {},
      components: {},
      requirements: [],
      risks: [],
      reviews: [],
      not_evaluated: "snippet",
      // An address that is not a web address is never made into a link.
      posting: posting({ id: 8, title: "BI Developer", source: "adzuna", is_snippet: true, url: "javascript:alert(1)" }),
    });
    const ruledOut = item({
      id: 43,
      stage: "filtered",
      score: null,
      eliminated: true,
      eliminations: [
        { reason: "workplace_type", posting: "onsite" },
        { reason: "salary_floor", posting_top: "60000", floor: "80000", origin: "structured" },
        { reason: "experience_cap", cap: 3, yours: 12 },
        { reason: "something_new" },
      ],
      posting: posting({ id: 9, title: "Office Analyst" }),
    });
    serve({
      ...QUIET,
      "GET /api/feed": (request) => {
        const view = new URL(request.url).searchParams.get("view");
        return json(200, feed(view === "waiting" ? [waiting] : view === "ruled_out" ? [ruledOut] : []));
      },
    });
    const user = userEvent.setup();
    page();

    expect(await screen.findByText(/Nothing has been judged yet/)).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Not judged yet (1)" }));
    expect(await screen.findByText(/Only its first lines are known/)).toBeInTheDocument();
    expect(screen.getByText("BI Developer")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "BI Developer" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Adzuna" })).toHaveAttribute("href", "https://www.adzuna.ca");

    await user.click(screen.getByRole("tab", { name: "Ruled out (1)" }));
    expect(await screen.findByText("It is onsite, which your filters leave out.")).toBeInTheDocument();
    expect(
      screen.getByText("Its pay tops out at 60000 a year, under your floor of 80000."),
    ).toBeInTheDocument();
    expect(screen.getByText("It accepts no more than 3 years of experience, and you have 12.")).toBeInTheDocument();
    // A reason this client has no sentence for is still named.
    expect(screen.getByText("Ruled out by: something new.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hide Example Corp" })).not.toBeInTheDocument();
  });

  it("saves to the board, sets a posting aside with a reason or none, and hides a company", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      ...QUIET,
      "GET /api/hidden-companies": () =>
        json(200, [{ id: 5, name: "Hidden Ltd", created_at: "2026-11-20T15:00:00Z" }]),
      "GET /api/feed": () => json(200, feed([item()])),
      "POST /api/feed/41/save": () => json(201, {}),
      "PUT /api/feed/41/dismissal": () => json(200, item()),
      "POST /api/feed/41/hide-company": () =>
        json(201, { id: 6, name: "Example Corp", created_at: "2026-11-29T15:00:00Z" }),
      "DELETE /api/hidden-companies/5": () => empty(),
    });
    const user = userEvent.setup();
    page();

    await user.click(await screen.findByRole("button", { name: "Save to board" }));
    expect(requests.some((r) => r.method === "POST" && r.url.endsWith("/api/feed/41/save"))).toBe(true);

    // One tap opens the reasons, one more picks one; a reason is asked for, never required.
    await user.click(screen.getByRole("button", { name: "Not for me: Data Analyst" }));
    await user.click(await screen.findByRole("menuitem", { name: "Not the kind of work I do" }));
    await user.click(screen.getByRole("button", { name: "Not for me: Data Analyst" }));
    await user.click(await screen.findByRole("menuitem", { name: "Skip the reason" }));
    const asides = requests.filter((r) => r.method === "PUT");
    expect(asides.every((r) => r.url.endsWith("/api/feed/41/dismissal"))).toBe(true);
    expect(await asides[0]?.json()).toEqual({ reason: "wrong_role" });
    expect(await asides[1]?.json()).toEqual({ reason: "" });

    await user.click(screen.getByRole("button", { name: "Hide Example Corp" }));
    expect(requests.some((r) => r.url.endsWith("/api/feed/41/hide-company"))).toBe(true);
    // What was hidden is listed with what was ruled out, above the postings, and nowhere else.
    expect(screen.queryByText("Companies you hid")).not.toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: /Ruled out/ }));
    await user.click(await screen.findByRole("button", { name: "Show Hidden Ltd again" }));
    expect(requests.some((r) => r.method === "DELETE")).toBe(true);
    const hidden = screen.getByText("Companies you hid");
    const posting = screen.getByText("Data Analyst");
    expect(hidden.compareDocumentPosition(posting) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("shows what another kind of work took off the score, on the posting's own words", async () => {
    serve({
      ...QUIET,
      "GET /api/feed": () =>
        json(
          200,
          feed([
            item({
              score: 30,
              role: "different",
              role_quote: "Strategic Finance Manager",
              breakdown: { mustHaveCoverage: 45, ghostRisk: 15, differentRole: -30 },
              components: { mustHaveCoverage: 0.75, ghostRisk: 1, seniorityFit: null },
            }),
          ]),
        ),
      "GET /api/feed/41": () => json(200, { ...item(), description_text: "" }),
    });
    const user = userEvent.setup();
    page();

    await user.click(await screen.findByRole("button", { name: /Why it is here/ }));
    const row = screen.getByRole("row", { name: /Another kind of work than your track/ });
    expect(row).toHaveTextContent("50% kept");
    expect(row).toHaveTextContent("-30.0 pts");
    expect(screen.getByRole("row", { name: /Seniority/ })).toHaveTextContent("not counted");
    expect(
      screen.getByText("Judged another kind of work than your track, on its words: “Strategic Finance Manager”."),
    ).toBeInTheDocument();
  });

  it("says why a posting was set aside and puts it back", async () => {
    document.cookie = "csrftoken=token";
    const aside = item({
      score: null,
      stage: "filtered",
      eliminated: true,
      eliminations: [{ reason: "dismissed", why: "wrong_role" }],
      dismissed_at: "2026-12-09T12:00:00Z",
      dismissed_reason: "wrong_role",
    });
    const unexplained = item({
      id: 42,
      posting: posting({ id: 8, title: "BI Analyst" }),
      eliminated: true,
      eliminations: [{ reason: "dismissed" }],
      dismissed_at: "2026-12-09T12:00:00Z",
    });
    const requests = serve({
      ...QUIET,
      "GET /api/feed": () => json(200, feed([aside, unexplained])),
      "DELETE /api/feed/41/dismissal": () => json(200, item()),
    });
    const user = userEvent.setup();
    page();

    expect(await screen.findByText("You set it aside: not the kind of work you do.")).toBeInTheDocument();
    expect(screen.getByText("You set it aside.")).toBeInTheDocument();
    // Neither is offered again: it is already set aside, and a company is hidden from a posting
    // still in play.
    expect(screen.queryByRole("button", { name: /Not for me/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Hide Example Corp" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Put back: Data Analyst" }));
    expect(requests.some((r) => r.method === "DELETE" && r.url.endsWith("/api/feed/41/dismissal"))).toBe(
      true,
    );
  });

  it("links a saved posting to its place on the board", async () => {
    serve({ ...QUIET, "GET /api/feed": () => json(200, feed([item({ application_id: 12 })])) });
    page();
    expect(await screen.findByRole("link", { name: "On your board" })).toHaveAttribute(
      "href",
      "/applications/12",
    );
    expect(screen.queryByRole("button", { name: "Save to board" })).not.toBeInTheDocument();
    // On the board, the board decides: it is not set aside from here.
    expect(screen.queryByRole("button", { name: /Not for me/ })).not.toBeInTheDocument();
  });

  it("asks once for a company's office in a city, with what is known filled in", async () => {
    document.cookie = "csrftoken=token";
    const review = {
      id: 3,
      kind: "office_unknown",
      detail: "Toronto, ON",
      posting: posting(),
      postings: [posting(), posting({ id: 8, title: "BI Analyst" }), posting({ id: 9, title: "Analyst" })],
      city: "Toronto",
      address: "",
      address_not_found: false,
      suggestion: null,
      look_up_on: "",
      lookup: null,
      created_at: "2026-11-29T12:00:00Z",
    };
    const other = posting({ company_name: "Other Inc" });
    const requests = serve({
      ...QUIET,
      "GET /api/reviews": () =>
        json(200, [
          review,
          { ...review, id: 4, posting: other, postings: [other], address: "1 Other Road, Toronto" },
        ]),
      "GET /api/feed": () => json(200, feed([])),
      "POST /api/reviews/3/office": () => empty(),
      "POST /api/reviews/4/dismiss": () => empty(),
    });
    const user = userEvent.setup();
    page();

    expect(
      await screen.findByText(/3 postings wait on it: Data Analyst, BI Analyst and Analyst\./),
    ).toBeInTheDocument();
    expect(screen.getByText(/Data Analyst names Toronto, ON\./)).toBeInTheDocument();
    const first = screen.getAllByRole("listitem").find((row) => within(row).queryByText("Example Corp"));
    if (!first) throw new Error("no review for Example Corp");
    expect(within(first).getByLabelText("City")).toHaveValue("Toronto");
    await user.type(within(first).getByLabelText("Street address"), "100 Example Street");
    await user.click(within(first).getByRole("button", { name: "Add the office" }));
    const added = requests.find((r) => r.url.endsWith("/api/reviews/3/office"));
    expect(await added?.json()).toEqual({
      address: "100 Example Street",
      city: "Toronto",
      latitude: null,
      longitude: null,
    });

    const second = screen.getAllByRole("listitem").find((row) => within(row).queryByText("Other Inc"));
    if (!second) throw new Error("no review for Other Inc");
    expect(within(second).getByLabelText("Street address")).toHaveValue("1 Other Road, Toronto");
    expect(within(second).getByText(/An address is on record; only the coordinates/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Skip the office of Other Inc" }));
    expect(requests.some((r) => r.url.endsWith("/api/reviews/4/dismiss"))).toBe(true);
  });

  it("fills in what the map found under the company's name, to be checked before it is added", async () => {
    document.cookie = "csrftoken=token";
    const question = {
      id: 3,
      kind: "office_unknown",
      detail: "Toronto, ON",
      posting: posting(),
      postings: [posting()],
      city: "Toronto",
      address: "Unknown",
      address_not_found: true,
      suggestion: {
        name: "Example",
        address: "100 Example Street",
        latitude: 43.6455,
        longitude: -79.381,
        link: "https://www.openstreetmap.org/node/123",
      },
      look_up_on: "",
      lookup: null,
      created_at: "2026-11-29T12:00:00Z",
    };
    const other = posting({ company_name: "Other Inc" });
    const requests = serve({
      ...QUIET,
      "GET /api/reviews": () =>
        json(200, [
          question,
          { ...question, id: 4, posting: other, postings: [other], address: "1 Nowhere Lane", suggestion: null },
        ]),
      "GET /api/feed": () => json(200, feed([])),
      "POST /api/reviews/3/office": () => empty(),
    });
    const user = userEvent.setup();
    page();

    expect(await screen.findByText(/OpenStreetMap has a place called “Example” at 100 Example Street/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "check it on the map" })).toHaveAttribute(
      "href",
      "https://www.openstreetmap.org/node/123",
    );
    const first = screen.getAllByRole("listitem").find((row) => within(row).queryByText("Example Corp"));
    if (!first) throw new Error("no review for Example Corp");
    // The map's find replaces a word on record that was no address.
    expect(within(first).getByLabelText("Street address")).toHaveValue("100 Example Street");
    expect(within(first).getByLabelText("Latitude, if you know it")).toHaveValue("43.6455");
    // Nothing is added until the person presses the button.
    expect(requests.some((r) => r.url.endsWith("/api/reviews/3/office"))).toBe(false);
    await user.click(within(first).getByRole("button", { name: "Add the office" }));
    const added = requests.find((r) => r.url.endsWith("/api/reviews/3/office"));
    expect(await added?.json()).toEqual({
      address: "100 Example Street",
      city: "Toronto",
      latitude: "43.6455",
      longitude: "-79.381",
    });

    const second = screen.getAllByRole("listitem").find((row) => within(row).queryByText("Other Inc"));
    if (!second) throw new Error("no review for Other Inc");
    expect(within(second).getByText(/could not place the address on record/)).toBeInTheDocument();
    expect(within(second).getByLabelText("Latitude, if you know it")).toHaveValue("");
  });

  it("looks an office up on the company's site when asked, and shows what it could check", async () => {
    document.cookie = "csrftoken=token";
    const lookup = {
      status: "found",
      domain: "example.com",
      address: "100 Example Street, Toronto",
      page: "https://example.com/contact",
      quote: "Our Toronto office: 100 Example Street, Toronto, ON",
      pages: [],
      latitude: 43.6455,
      longitude: -79.381,
      outcome: "",
      finished_at: "2026-11-29T12:01:00Z",
    };
    const base = {
      id: 3,
      kind: "office_unknown",
      detail: "Toronto, ON",
      posting: posting(),
      postings: [posting()],
      city: "Toronto",
      address: "",
      address_not_found: false,
      suggestion: null,
      look_up_on: "example.com",
      lookup: null,
      created_at: "2026-11-29T12:00:00Z",
    };
    const other = posting({ company_name: "Other Inc" });
    const third = posting({ company_name: "Third Co" });
    const others = [
      {
        ...base, id: 4, posting: other, postings: [other], look_up_on: "",
        lookup: {
          ...lookup, status: "nothing_found", domain: "other.example", address: "", page: "", quote: "",
          latitude: null, longitude: null,
          pages: [{ url: "https://other.example/careers", title: "Careers at Other" }],
        },
      },
      {
        ...base, id: 5, posting: third, postings: [third], look_up_on: "third.example",
        lookup: { ...lookup, status: "not_evaluated", domain: "third.example", outcome: "over_budget" },
      },
    ];
    let asked = false;
    const requests = serve({
      ...QUIET,
      "GET /api/reviews": () =>
        json(200, [asked ? { ...base, look_up_on: "", lookup } : base, ...others]),
      "GET /api/feed": () => json(200, feed([])),
      "POST /api/reviews/3/look-up": () => {
        asked = true;
        return json(202, { ...lookup, status: "looking" });
      },
    });
    const user = userEvent.setup();
    page();

    const button = await screen.findByRole("button", { name: "Look it up on example.com" });
    // Said beside each button: a paid call, counted for the person.
    expect(screen.getAllByText(/a few cents, counted in your daily calls/)).toHaveLength(2);
    await user.click(button);
    expect(requests.some((r) => r.url.endsWith("/api/reviews/3/look-up"))).toBe(true);

    // What the site gives fills the form, with the page and its words, to be checked.
    expect(await screen.findByText(/example.com gives “100 Example Street, Toronto”/)).toBeInTheDocument();
    expect(screen.getByText(/reads: “Our Toronto office: 100 Example Street, Toronto, ON”/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "page" })).toHaveAttribute("href", "https://example.com/contact");
    const first = screen.getAllByRole("listitem").find((row) => within(row).queryByText("Example Corp"));
    if (!first) throw new Error("no review for Example Corp");
    expect(within(first).getByLabelText("Street address")).toHaveValue("100 Example Street, Toronto");
    expect(within(first).getByLabelText("Longitude")).toHaveValue("-79.381");
    expect(screen.queryByRole("button", { name: "Look it up on example.com" })).not.toBeInTheDocument();

    // Nothing that could be checked: the site's pages it found, to read.
    expect(screen.getByText(/Nothing on other.example gave an address in Toronto/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Careers at Other" })).toHaveAttribute(
      "href",
      "https://other.example/careers",
    );
    // A lookup that did not run says why, and can be asked for again.
    expect(screen.getByText(/did not finish: your model calls for today are used up/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Look it up on third.example" })).toBeInTheDocument();
  });

  it("shows the guest an empty feed and nothing to press", async () => {
    serve({ ...QUIET, "GET /api/feed": () => json(200, feed([], { ranked: 0, waiting: 0, ruled_out: 0 })) });
    page(GUEST);
    expect(await screen.findByText(/The demo collects no postings/)).toBeInTheDocument();
    expect(await screen.findByRole("tab", { name: "Ranked (0)" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save to board" })).not.toBeInTheDocument();
  });
});
