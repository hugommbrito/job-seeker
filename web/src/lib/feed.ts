import type { DismissReason, PostingBrief } from "@/api/feed";

/** What a requirement's verdict means, in a word. */
export const VERDICT_LABELS: Record<string, string> = {
  met: "Met",
  partial: "Partly",
  missing: "Missing",
  unknown: "Not known",
};

/** Why code changed or withheld the model's verdict on a requirement. */
export const FLAG_LABELS: Record<string, string> = {
  evidence_level:
    "Your evidence here is of leading or overseeing, and the posting asks for doing: counted as partly met.",
  no_evidence_cited: "Called met with nothing from your experience behind it: not counted.",
  unknown_bullet: "Rested on experience that is not in your bank: not counted.",
  quote_not_in_posting: "Rested on words the posting does not contain: not counted.",
  not_judged: "The model gave no answer on this one.",
};

/**
 * Why a posting is not for the person, in the order the menu offers them. The empty reason is
 * offered last, apart: a reason is asked for, never required.
 */
export const DISMISS_REASONS: [DismissReason, string][] = [
  ["wrong_role", "Not the kind of work I do"],
  ["seniority", "Wrong level"],
  ["place", "Location or workplace"],
  ["pay", "Pay"],
  ["company", "Not this company or team"],
  ["other", "Something else"],
];

/** A posting the person set aside, in a sentence, by the reason they gave. */
const SET_ASIDE_TEXT: Record<string, string> = {
  wrong_role: "You set it aside: not the kind of work you do.",
  seniority: "You set it aside: the wrong level for you.",
  place: "You set it aside for its location or workplace.",
  pay: "You set it aside for its pay.",
  company: "You set it aside for the company or team.",
  other: "You set it aside for another reason.",
};

/** Why a posting has no verdict yet. An empty reason means it is waiting its turn. */
export const NOT_EVALUATED_LABELS: Record<string, string> = {
  snippet:
    "Only its first lines are known. Open it and add its full text from “Add posting” to have it judged.",
  no_tracks: "You have no active track with experience to judge it against.",
  unavailable: "This server has no model set up yet. It will be judged once it has.",
  over_budget: "Today's limit on model calls is used up. It will be tried again tomorrow.",
  paused: "Judging is paused (AI usage). It will be judged once it is resumed.",
  denied: "Your account is not allowed model calls.",
  refused: "The model declined to read this posting.",
  truncated: "The model's answer was cut short. It is asked again only when the judging prompt changes.",
  invalid: "The model's answer could not be used. It is asked again only when the judging prompt changes.",
  error: "The model could not be reached. It will be tried again.",
};

/** Where a posting stands in the line for judging, and roughly when its turn comes. */
export function inLineText(position: number | null | undefined, perDay: number | null | undefined): string {
  if (position === null || position === undefined) {
    return "Waiting its turn: the closest postings are judged first, a few each day.";
  }
  const place = `Number ${position} in line to be judged`;
  if (perDay === 0) return `${place}. Judging is off: Settings → Ranking sets 0 a day.`;
  if (perDay === null || perDay === undefined) {
    return `${place}. Nothing is judged until your ranking settings are fixed in Settings.`;
  }
  const days = Math.ceil(position / perDay);
  return `${place}: about ${days === 1 ? "a day" : `${days} days`} away, at ${perDay} a day.`;
}

export function notEvaluatedText(
  reason: string,
  position?: number | null,
  perDay?: number | null,
): string {
  if (!reason) return inLineText(position, perDay);
  return NOT_EVALUATED_LABELS[reason] ?? `Not judged yet (${reason}).`;
}

function words(value: unknown): string {
  if (Array.isArray(value)) return value.map(String).join("; ");
  return String(value ?? "").replaceAll("_", " ");
}

/**
 * One stored elimination in a sentence: which filter ruled the posting out, and on what fact.
 * A reason this client does not know is still shown, by its name: nothing is ruled out in
 * silence.
 */
export function eliminationText(elimination: Record<string, unknown>): string {
  switch (elimination.reason) {
    case "workplace_type":
      return `It is ${words(elimination.posting)}, which your filters leave out.`;
    case "location":
      return `It is in ${words(elimination.posting)}, outside the places you set.`;
    case "salary_floor":
      return `Its pay tops out at ${words(elimination.posting_top)} a year, under your floor of ${words(elimination.floor)}.`;
    case "seniority":
      return `Its title says ${words(elimination.posting)}, a level your filters leave out.`;
    case "employment_type":
      return `It is ${words(elimination.posting)} work, which your filters leave out.`;
    case "commute":
      return `Its office is ${words(elimination.km)} km from home, past your limit of ${words(elimination.cap)} km.`;
    case "experience_cap":
      return `It accepts no more than ${words(elimination.cap)} years of experience, and you have ${words(elimination.yours)}.`;
    case "hidden_company":
      return "You hid this company. It is listed above, where you can show it again.";
    case "dismissed":
      return SET_ASIDE_TEXT[String(elimination.why ?? "")] ?? "You set it aside.";
    default:
      return `Ruled out by: ${words(elimination.reason)}.`;
  }
}

/** A fact a filter needed and did not have. It never rules a posting out. */
export function reviewText(review: Record<string, string>): string {
  return `${words(review.field)}: ${review.reason ?? "not known"}`;
}

const PERIODS: Record<string, string> = {
  year: "a year",
  month: "a month",
  week: "a week",
  day: "a day",
  hour: "an hour",
};

/** The posting's pay as it states it, or nothing. Decimals arrive as strings. */
export function salaryText(posting: PostingBrief): string {
  const amounts = [posting.salary_min, posting.salary_max]
    .filter((amount): amount is string => amount !== null && amount !== undefined)
    .map((amount) => Number(amount).toLocaleString("en-CA", { maximumFractionDigits: 0 }));
  if (amounts.length === 0) return "";
  const range = [...new Set(amounts)].join(" to ");
  const period = PERIODS[posting.salary_period] ?? "";
  return [posting.salary_currency, range, period].filter(Boolean).join(" ");
}

const WORKPLACES: Record<string, string> = { remote: "Remote", hybrid: "Hybrid", onsite: "On site" };

/** Company, place and how the work is done, joined for one line. */
export function whereText(posting: PostingBrief): string {
  return [posting.company_name, posting.location_text, WORKPLACES[posting.workplace_type]]
    .filter(Boolean)
    .join(" · ");
}

/**
 * A posting's address, when it is safe to make a link of. It comes from outside (project rule
 * 6), so anything that is not a plain web address is shown as text and never followed.
 */
export function webAddress(url: string): string | null {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
  } catch {
    return null;
  }
}
