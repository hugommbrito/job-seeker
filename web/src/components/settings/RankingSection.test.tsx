import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { RankingSection } from "@/components/settings/RankingSection";
import { renderPage } from "@/test/render";
import { json, serve } from "@/test/server";

const SOFT = {
  weights: { mustHaveCoverage: 30, salaryFit: 10 },
  commute: {
    full_credit_km: 5,
    zero_at_km: 30,
    transit_ladder: [],
    hybrid_days: 3,
    onsite_days: 5,
    unknown_office_credit: 0.5,
  },
  salary_target: null,
  preferred_domains: ["fintech"],
  languages: ["en"],
  extra_skills: [],
  judged_per_day: 20,
  different_role_factor: 0.5,
};

const PROFILE = {
  timezone: "America/Toronto",
  hard: {},
  soft: SOFT,
  notify: { follow_up_after_days: 14 },
  home: null,
  onboarded: true,
};

describe("RankingSection", () => {
  it("saves the weights and preferences whole, keeping what it does not edit", async () => {
    document.cookie = "csrftoken=token";
    const requests = serve({ "PATCH /api/profile": () => json(200, PROFILE) });
    const user = userEvent.setup();
    renderPage(<RankingSection profile={PROFILE as never} />);

    const salary = screen.getByLabelText("Salary against your target");
    expect(salary).toHaveValue("10");
    // A component the stored weights do not mention is shown at 0, not hidden.
    expect(screen.getByLabelText("Seniority")).toHaveValue("0");
    await user.clear(salary);
    await user.type(salary, "25");
    await user.type(screen.getByLabelText("Salary you are aiming for (a year)"), "110000");
    await user.type(screen.getByLabelText("Languages you work in"), ", fr");
    // A share in the profile, a percentage here.
    const kept = screen.getByLabelText("Score kept for another kind of work (%)");
    expect(kept).toHaveValue("50");
    await user.clear(kept);
    await user.type(kept, "30");
    await user.click(screen.getByRole("button", { name: "Save" }));

    const sent = (await requests[0]!.json()) as {
      soft: Omit<typeof SOFT, "weights" | "salary_target"> & {
        weights: Record<string, number>;
        salary_target: unknown;
      };
    };
    expect(sent.soft.weights.salaryFit).toBe(25);
    expect(sent.soft.weights.mustHaveCoverage).toBe(30);
    expect(sent.soft.weights.seniorityFit).toBe(0);
    expect(sent.soft.salary_target).toEqual({ amount: "110000", currency: "CAD", period: "year" });
    expect(sent.soft.languages).toEqual(["en", "fr"]);
    expect(sent.soft.preferred_domains).toEqual(["fintech"]);
    expect(sent.soft.different_role_factor).toBe(0.3);
    // The commute's settings are not on this form and are sent back as they were.
    expect(sent.soft.commute).toEqual(SOFT.commute);
  });
});
