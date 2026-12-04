/**
 * How much evidence stands behind something: all of it, part of it, none, or not known. The same
 * four marks say how a requirement is met and how directly a bullet shows the work, so the two
 * read as one scale everywhere.
 */
export type Fill = "full" | "half" | "open" | "unknown";

/** A requirement's verdict as a fill: met, partly met, missing, or not known. */
export const VERDICT_FILLS: Record<string, Fill> = {
  met: "full",
  partial: "half",
  missing: "open",
  unknown: "unknown",
};

/** An evidence level as a fill: did the work, directed it, or oversaw it. */
export const LEVEL_FILLS: Record<string, Fill> = {
  hands_on: "full",
  led: "half",
  supervised: "open",
};
