/** What each point of the fit scale means, from 1 to 5. */
export const FIT_LABELS = [
  "Not for me",
  "Unlikely",
  "Maybe",
  "Good",
  "Would apply today",
] as const;

/** Where a labelled posting stood in the ranking, for the count of labels only. */
export const PLACE_LABELS: Record<string, string> = {
  ruled_out: "Ruled out",
  not_judged: "Not judged",
  judged: "Judged",
};
