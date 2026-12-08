import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { FactsSection } from "@/components/settings/FactsSection";
import { renderPage } from "@/test/render";
import { json, serve } from "@/test/server";

const EMPTY = {
  residence: "",
  relocation: "",
  relocation_note: "",
  start: "",
  salaries: [],
  work_rights: [],
};

describe("Application facts", () => {
  it("saves a salary figure and a country, with amounts as numbers", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/cv/facts": () => json(200, EMPTY),
      "PUT /api/cv/facts": async (request) => json(200, await request.json()),
    });
    const user = userEvent.setup();
    renderPage(<FactsSection />, { route: "/settings", path: "/settings" });
    await user.type(await screen.findByLabelText("Where you live, or will live for this work"), "Toronto, ON, Canada");
    await user.click(screen.getByRole("button", { name: "Add a figure" }));
    await user.type(screen.getByLabelText("Amount of figure 1"), "90000");
    await user.click(screen.getByRole("button", { name: "Add a country" }));
    await user.type(screen.getByLabelText("Country 1"), "Canada");
    await user.click(screen.getByLabelText("Needs sponsorship"));
    await user.click(screen.getByRole("button", { name: "Save" }));
    const sent = requests.find((request) => request.method === "PUT");
    expect(await sent?.json()).toEqual({
      ...EMPTY,
      residence: "Toronto, ON, Canada",
      salaries: [{ currency: "CAD", period: "year", amount: 90000, up_to: null }],
      work_rights: [{ country: "Canada", status: "citizen", needs_sponsorship: true }],
    });
    expect(await screen.findByRole("button", { name: "Saved" })).toBeInTheDocument();
  });
});
