import type { Outcome, Stage } from "@/lib/stages";

/** What a tag says about the thing it labels. Colour is never the only signal: the words are. */
export type Tone = "neutral" | "brand" | "success" | "warning" | "danger" | "info";

/** A tinted pill: the tone's colour as text on a tenth of itself. Each pair is at least 4.5:1. */
export const TONE_PILLS: Record<Tone, string> = {
  neutral: "bg-secondary text-secondary-foreground",
  brand: "bg-primary/10 text-primary dark:bg-primary/15",
  success: "bg-success/10 text-success dark:bg-success/15",
  warning: "bg-warning/10 text-warning dark:bg-warning/15",
  danger: "bg-destructive/10 text-destructive dark:bg-destructive/15",
  info: "bg-info/10 text-info dark:bg-info/15",
};

/** The dot that goes with a tone, for column heads and legends. */
export const TONE_DOTS: Record<Tone, string> = {
  neutral: "bg-muted-foreground/50",
  brand: "bg-primary",
  success: "bg-success",
  warning: "bg-warning",
  danger: "bg-destructive",
  info: "bg-info",
};

/** Whose move it is: still yours (grey), with the employer (indigo), or a good end (green).
 * Three meanings only, so no two stages are told apart by a near shade of the same blue. */
export const STAGE_TONES: Record<Stage, Tone> = {
  discovered: "neutral",
  saved: "neutral",
  preparing: "neutral",
  applied: "brand",
  confirmed: "brand",
  recruiter: "brand",
  interviews: "brand",
  offer: "success",
  accepted: "success",
};

export const OUTCOME_TONES: Record<Outcome, Tone> = {
  rejected: "danger",
  ghosted: "warning",
  withdrawn: "neutral",
};
