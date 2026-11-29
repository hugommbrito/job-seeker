import type { EvidenceLevel, Role, RoleKind } from "@/api/experience";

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
