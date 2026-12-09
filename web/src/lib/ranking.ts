/** Each thing a posting is scored on, in the words the breakdown uses. */
export const COMPONENT_LABELS: Record<string, string> = {
  mustHaveCoverage: "Must-have requirements you meet",
  niceToHaveCoverage: "Nice-to-have requirements you meet",
  seniorityFit: "Seniority",
  stackOverlap: "Skills in common",
  domainMatch: "A field you prefer",
  languageBonus: "A language you speak",
  salaryFit: "Salary against your target",
  transparency: "How much the posting discloses",
  ghostRisk: "Signs the posting is live",
  commuteDistance: "Distance from home",
  officeTransit: "Transit at the office",
  companyFocus: "Your focus on the company",
};

/** Components that are a lean of the person's, not a fact: at rest they have nothing to show. */
export const LEANS = new Set(["companyFocus"]);

/** Components a remote job has no part in: there is no commute to score (ADR 0051). */
export const COMMUTE = new Set(["commuteDistance", "officeTransit"]);

/** The breakdown's line for what another kind of work took off the score: not a component. */
export const DIFFERENT_ROLE = "differentRole";
