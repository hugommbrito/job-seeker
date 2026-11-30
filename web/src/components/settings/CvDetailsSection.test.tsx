import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { CvDetailsSection } from "@/components/settings/CvDetailsSection";
import { renderPage } from "@/test/render";
import { json, serve } from "@/test/server";

const EMPTY = {
  name: "",
  headline: "",
  location: "",
  email: "",
  phone: "",
  links: [],
  languages: [],
  summary: "",
};

describe("CV details", () => {
  it("saves the top of every CV, with the lists split", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/cv/details": () => json(200, EMPTY),
      "PUT /api/cv/details": async (request) => json(200, await request.json()),
    });
    const user = userEvent.setup();
    renderPage(<CvDetailsSection />, { route: "/settings", path: "/settings" });
    await user.type(await screen.findByLabelText("Your name"), "Sam Placeholder");
    await user.type(screen.getByLabelText("Languages, separated by commas"), "English (native), French (B2)");
    await user.click(screen.getByRole("button", { name: "Save" }));
    const sent = requests.find((request) => request.method === "PUT");
    expect(await sent?.json()).toEqual({
      ...EMPTY,
      name: "Sam Placeholder",
      languages: ["English (native)", "French (B2)"],
    });
    expect(await screen.findByRole("button", { name: "Saved" })).toBeInTheDocument();
  });
});
