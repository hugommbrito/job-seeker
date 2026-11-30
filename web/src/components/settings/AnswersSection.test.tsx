import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { AnswersSection } from "@/components/settings/AnswersSection";
import { renderPage } from "@/test/render";
import { json, serve } from "@/test/server";

const SALARY = {
  id: 3,
  kind: "salary",
  question: "",
  text: "Between 90,000 and 100,000 a year.",
  language: "en",
  updated_at: "2026-11-30T15:00:00Z",
};

describe("screening answers", () => {
  it("lists the answers and adds one", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({
      "GET /api/cv/answers": () => json(200, [SALARY]),
      "POST /api/cv/answers": () => json(201, { ...SALARY, id: 4 }),
    });
    const user = userEvent.setup();
    renderPage(<AnswersSection />, { route: "/settings", path: "/settings" });
    expect(await screen.findByText("Between 90,000 and 100,000 a year.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add an answer" }));
    await user.selectOptions(screen.getByLabelText("Question"), "authorisation");
    await user.type(screen.getByLabelText("Your answer"), "Permanent resident of Canada.");
    await user.click(screen.getByRole("button", { name: "Add the answer" }));
    const sent = requests.find((request) => request.method === "POST");
    expect(await sent?.json()).toEqual({
      kind: "authorisation",
      question: "",
      text: "Permanent resident of Canada.",
      language: "en",
    });
  });
});
