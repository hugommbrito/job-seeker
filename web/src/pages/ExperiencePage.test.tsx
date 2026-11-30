import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { formatPartialDate, formatPeriod } from "@/lib/experience";
import { ExperiencePage } from "@/pages/ExperiencePage";
import { GUEST, renderPage } from "@/test/render";
import { empty, json, serve } from "@/test/server";

const STAMP = { created_at: "2026-11-20T15:00:00Z", updated_at: "2026-11-20T15:00:00Z" };

const BULLETS = [
  {
    id: 11,
    role_id: 1,
    text: "Built the weekly sales dashboard",
    evidence_level: "hands_on",
    metrics: ["40 store managers"],
    skills: ["SQL", "Power BI"],
    track_ids: [5],
    position: 0,
    ...STAMP,
  },
  {
    id: 12,
    role_id: 1,
    text: "Reviewed the returns forecast",
    evidence_level: "supervised",
    metrics: [],
    skills: [],
    track_ids: [],
    position: 1,
    ...STAMP,
  },
];

const ROLES = [
  {
    id: 1,
    kind: "work",
    title: "Data Analyst",
    organisation: "Example Corp",
    location: "Toronto, ON",
    started: "2022-09",
    ended: "",
    is_current: true,
    summary: "",
    bullets: BULLETS,
    ...STAMP,
  },
  {
    id: 2,
    kind: "education",
    title: "Bachelor of Commerce",
    organisation: "Example College",
    location: "",
    started: "2016",
    ended: "2020",
    is_current: false,
    summary: "",
    bullets: [],
    ...STAMP,
  },
];

const TRACKS = [
  {
    id: 5,
    name: "Data analysis",
    target_titles: [],
    summary: "",
    filter_overrides: { workplace_types: null, locations: null, seniority: null },
    active: true,
    created_at: "2026-11-20T15:00:00Z",
  },
];

const NO_AUDIT = { sources: ["Your bank"], items: [] };

function page(user?: typeof GUEST) {
  renderPage(<ExperiencePage />, { route: "/experience", path: "/experience", user });
}

describe("a date as precise as it was given", () => {
  it("shows a year as a year and a month as a month", () => {
    expect(formatPartialDate("2021")).toBe("2021");
    expect(formatPartialDate("2021-03")).toMatch(/Mar\.? 2021/);
    expect(formatPartialDate("")).toBe("");
    expect(formatPeriod({ started: "2016", ended: "2020", is_current: false })).toBe("2016 – 2020");
    expect(formatPeriod({ started: "2022", ended: "", is_current: true })).toBe("2022 – present");
    expect(formatPeriod({ started: "", ended: "", is_current: false })).toBe("");
  });
});

describe("ExperiencePage", () => {
  it("shows each role with its bullets and how the person was involved", async () => {
    serve({
      "GET /api/experience/roles": () => json(200, ROLES),
      "GET /api/tracks": () => json(200, TRACKS),
      "GET /api/experience/audit": () => json(200, NO_AUDIT),
    });
    page();
    expect(await screen.findByText("Built the weekly sales dashboard")).toBeInTheDocument();
    expect(screen.getByText("Hands-on")).toBeInTheDocument();
    expect(screen.getByText("Supervised")).toBeInTheDocument();
    expect(
      await screen.findByText("Skills: SQL, Power BI · Numbers: 40 store managers · Tracks: Data analysis"),
    ).toBeInTheDocument();
    expect(screen.getByText(/2022 – present · Toronto, ON · Work/)).toBeInTheDocument();
    expect(screen.getByText("2016 – 2020 · Education")).toBeInTheDocument();
    expect(screen.getByText("No bullets yet.")).toBeInTheDocument();
  });

  it("adds a bullet only once a level is chosen, and sends the lists split", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/experience/roles": () => json(200, [ROLES[1]]),
      "GET /api/tracks": () => json(200, TRACKS),
      "GET /api/experience/audit": () => json(200, NO_AUDIT),
      "POST /api/experience/roles/2/bullets": () => json(201, { ...BULLETS[0], role_id: 2 }),
    });
    const user = userEvent.setup();
    page();
    await user.click(await screen.findByRole("button", { name: "Add bullet" }));
    await user.type(screen.getByLabelText("What you did"), "Wrote a thesis on pricing");
    // No level is preselected, and the form does not go without one.
    expect(screen.getByLabelText("How you were involved")).toHaveValue("");
    await user.click(screen.getByRole("button", { name: "Add bullet" }));
    expect(requests.some((request) => request.method === "POST")).toBe(false);

    await user.selectOptions(screen.getByLabelText("How you were involved"), "hands_on");
    await user.type(screen.getByLabelText("Skills"), "Pricing, Excel ,");
    await user.click(screen.getByLabelText("Data analysis"));
    await user.click(screen.getByRole("button", { name: "Add bullet" }));

    const sent = requests.find((request) => request.method === "POST");
    expect(await sent?.json()).toEqual({
      text: "Wrote a thesis on pricing",
      evidence_level: "hands_on",
      skills: ["Pricing", "Excel"],
      metrics: [],
      track_ids: [5],
    });
  });

  it("moves a bullet and asks before removing a role with bullets", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/experience/roles": () => json(200, ROLES),
      "GET /api/tracks": () => json(200, TRACKS),
      "GET /api/experience/audit": () => json(200, NO_AUDIT),
      "PATCH /api/experience/bullets/12": () => json(200, BULLETS[1]),
      "DELETE /api/experience/roles/1": () => empty(),
    });
    const user = userEvent.setup();
    page();
    await screen.findByText("Reviewed the returns forecast");
    const [firstUp, secondUp] = screen.getAllByRole("button", { name: "Move up" });
    expect(firstUp).toBeDisabled();
    await user.click(secondUp!);
    const moved = requests.find((request) => request.method === "PATCH");
    expect(await moved?.json()).toEqual({ position: 0 });

    await user.click(screen.getByRole("button", { name: "Remove Data Analyst" }));
    expect(requests.some((request) => request.method === "DELETE")).toBe(false);
    const confirm = screen.getByRole("alertdialog", { name: "Remove role" });
    expect(confirm).toHaveTextContent("Remove this role and its 2 bullet(s)?");
    await user.click(within(confirm).getByRole("button", { name: "Remove" }));
    expect(requests.some((request) => request.method === "DELETE")).toBe(true);
  });

  it("lists where the sources disagree, and ticks a difference off", async () => {
    document.cookie = "csrftoken=token";
    const item = {
      key: "a".repeat(64),
      field: "started",
      organisation: "Example Corp",
      title: "Data Analyst",
      values: [
        { source: "Your bank", value: "Sep 2022" },
        { source: "CV · cv.pdf · 2026-11-20", value: "Oct 2022" },
      ],
      checked: false,
    };
    const audit = { sources: ["Your bank", "CV · cv.pdf · 2026-11-20"], items: [item] };
    const requests = serve({
      "GET /api/experience/roles": () => json(200, ROLES),
      "GET /api/tracks": () => json(200, TRACKS),
      "GET /api/experience/audit": () => json(200, audit),
      "POST /api/experience/audit/marks": () =>
        json(200, { ...audit, items: [{ ...item, checked: true }] }),
    });
    const user = userEvent.setup();
    page();
    expect(await screen.findByText("Do your sources agree?")).toBeInTheDocument();
    expect(screen.getByText("1 of 1 to look at.")).toBeInTheDocument();
    expect(screen.getByText("Start date · Data Analyst at Example Corp")).toBeInTheDocument();
    expect(screen.getByText("Oct 2022")).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "Seen: Start date at Example Corp" }));
    const sent = requests.find((request) => request.method === "POST");
    expect(await sent?.json()).toEqual({ key: item.key, checked: true });
    expect(await screen.findByText("Every difference is ticked off.")).toBeInTheDocument();
  });

  it("shows no audit while the bank is the only source", async () => {
    serve({
      "GET /api/experience/roles": () => json(200, ROLES),
      "GET /api/tracks": () => json(200, TRACKS),
      "GET /api/experience/audit": () => json(200, NO_AUDIT),
    });
    page();
    await screen.findByText("Built the weekly sales dashboard");
    expect(screen.queryByText("Do your sources agree?")).not.toBeInTheDocument();
  });

  it("gives the guest nothing to change", async () => {
    serve({
      "GET /api/experience/roles": () => json(200, ROLES),
      "GET /api/tracks": () => json(200, TRACKS),
      "GET /api/experience/audit": () => json(200, NO_AUDIT),
    });
    page(GUEST);
    expect(await screen.findByText("Built the weekly sales dashboard")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add|Edit|Remove|Move/ })).not.toBeInTheDocument();
  });
});
