import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { SearchesSection } from "@/components/settings/SearchesSection";
import { renderPage } from "@/test/render";
import { empty, json, serve } from "@/test/server";

const SEARCH = {
  id: 4,
  name: "Analyst roles",
  what: "data analyst",
  where: "Toronto",
  max_days_old: 14,
  active: true,
  last_run_at: "2026-11-28T15:00:00Z",
  last_error: "",
  matches: 12,
  created_at: "2026-11-20T15:00:00Z",
};

describe("SearchesSection", () => {
  it("lists each search with what it has found, credits the source, and saves a new one", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/searches": () =>
        json(200, {
          available: true,
          searches: [SEARCH, { ...SEARCH, id: 5, name: "Refused", last_error: "http_429" }],
        }),
      "POST /api/searches": () => json(201, SEARCH),
      "PATCH /api/searches/4": () => json(200, { ...SEARCH, active: false }),
      "DELETE /api/searches/5": () => empty(),
    });
    const user = userEvent.setup();
    renderPage(<SearchesSection />);
    expect(await screen.findByText(/12 posting\(s\) so far/)).toBeInTheDocument();
    expect(screen.getByText(/asked to be left alone/)).toBeInTheDocument();
    // The source asks to be named wherever its results are used.
    expect(screen.getByRole("link", { name: "Adzuna" })).toHaveAttribute("href", "https://www.adzuna.ca");
    expect(screen.queryByText(/not set up to run searches yet/)).not.toBeInTheDocument();

    await user.click(screen.getAllByRole("checkbox", { name: "Running" })[0]!);
    const paused = requests.find((request) => request.method === "PATCH");
    expect(await paused?.json()).toEqual({ active: false });

    await user.type(screen.getByLabelText("Name"), "BI roles");
    await user.type(screen.getByLabelText("Keywords"), "bi analyst");
    await user.click(screen.getByRole("button", { name: "Save search" }));
    const created = requests.find((request) => request.method === "POST");
    expect(await created?.json()).toEqual({
      name: "BI roles",
      what: "bi analyst",
      where: "",
      max_days_old: 14,
      active: true,
    });

    await user.click(screen.getByRole("button", { name: "Remove Refused" }));
    expect(requests.some((request) => request.method === "DELETE")).toBe(true);
  });

  it("says so when the server cannot run searches yet", async () => {
    serve({ "GET /api/searches": () => json(200, { available: false, searches: [] }) });
    renderPage(<SearchesSection />);
    expect(await screen.findByText(/not set up to run searches yet/)).toBeInTheDocument();
  });
});
