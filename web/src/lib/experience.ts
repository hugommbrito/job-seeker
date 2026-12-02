import type { EvidenceLevel, ImportKind, Role, RoleKind } from "@/api/experience";

export const EVIDENCE_LABELS: Record<EvidenceLevel, string> = {
  hands_on: "Hands-on",
  led: "Led",
  supervised: "Supervised",
};

/** What each level claims, in the words the page shows next to the choice. */
export const EVIDENCE_MEANING: Record<EvidenceLevel, string> = {
  hands_on: "you did the work yourself",
  led: "you directed the people who did it",
  supervised: "you oversaw or reviewed it",
};

export const EVIDENCE_LEVELS = Object.keys(EVIDENCE_LABELS) as EvidenceLevel[];

export const KIND_LABELS: Record<RoleKind, string> = {
  work: "Work",
  education: "Education",
  project: "Project",
  volunteer: "Volunteer",
  other: "Other",
};

export const ROLE_KINDS = Object.keys(KIND_LABELS) as RoleKind[];

/** "2021" or "2021-03": a date keeps the precision it was given, never a made-up month or day. */
export const PARTIAL_DATE = "[0-9]{4}(-(0[1-9]|1[0-2]))?";

const MONTH_FORMAT = new Intl.DateTimeFormat("en-CA", { month: "short", year: "numeric" });

export function formatPartialDate(value: string): string {
  const [year, month] = value.split("-").map(Number);
  if (!year) return "";
  return month ? MONTH_FORMAT.format(new Date(year, month - 1, 1)) : String(year);
}

/** "Sep 2022 – present", "2020 – Aug 2022", or nothing when no date was given. */
export function formatPeriod(role: Pick<Role, "started" | "ended" | "is_current">): string {
  const start = formatPartialDate(role.started);
  const end = role.is_current ? "present" : formatPartialDate(role.ended);
  if (start && end) return `${start} – ${end}`;
  if (start) return `From ${start}`;
  if (end) return role.is_current ? "Current" : `Until ${end}`;
  return "";
}

export const IMPORT_KIND_LABELS: Record<ImportKind, string> = {
  cv: "CV",
  profile_export: "Profile export",
  other: "Other",
};

export const IMPORT_KINDS = Object.keys(IMPORT_KIND_LABELS) as ImportKind[];

/** Why a document produced no proposal, in words a person can act on. */
const IMPORT_ERRORS: Record<string, string> = {
  no_text: "No text could be read from this file. A scanned document has none: paste the text instead.",
  too_long: "This is longer than a CV or a profile export. Paste the part about your work.",
  damaged: "The file could not be opened.",
  encrypted: "The file is protected by a password.",
  unavailable: "No model is set up on this server, so nothing was proposed.",
  over_budget: "Today's limit of model calls has been reached. Try again tomorrow.",
  paused: "The owner has paused reading CVs. Try again once it is resumed.",
  denied: "This account cannot have documents read.",
  refused: "The model declined to read this document.",
  truncated: "The document was too long to read in one go.",
  stalled: "The reading did not finish.",
};

export function importErrorMessage(error: string): string {
  return IMPORT_ERRORS[error] ?? "The reading failed.";
}
