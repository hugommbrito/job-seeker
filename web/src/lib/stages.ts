import type { components } from "@/api/schema";

export type Stage = components["schemas"]["Stage"];
export type Outcome = components["schemas"]["Outcome"];

/** Board order. A card moves left to right as the application progresses. */
export const STAGES: readonly Stage[] = [
  "discovered",
  "saved",
  "preparing",
  "applied",
  "confirmed",
  "recruiter",
  "interviews",
  "offer",
  "accepted",
];

/** Stages in which the applicant waits on the employer: the 45-day clock applies to them. The
 * server's AWAITING_EMPLOYER. */
export const WAITING_ON_EMPLOYER: ReadonlySet<Stage> = new Set<Stage>([
  "applied",
  "confirmed",
  "recruiter",
  "interviews",
]);

export const OUTCOMES: readonly Outcome[] = ["rejected", "ghosted", "withdrawn"];

export const STAGE_LABELS: Record<Stage, string> = {
  discovered: "Discovered",
  saved: "Saved",
  preparing: "Preparing",
  applied: "Applied",
  confirmed: "Confirmed",
  recruiter: "Recruiter",
  interviews: "Interviews",
  offer: "Offer",
  accepted: "Accepted",
};

export const OUTCOME_LABELS: Record<Outcome, string> = {
  rejected: "Rejected",
  ghosted: "Ghosted",
  withdrawn: "Withdrawn",
};

export function isStage(value: string): value is Stage {
  return (STAGES as readonly string[]).includes(value);
}

export function isOutcome(value: string): value is Outcome {
  return (OUTCOMES as readonly string[]).includes(value);
}
