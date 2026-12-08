import type { TaskSetting } from "@/api/ai";
import { formatInstant } from "@/lib/dates";

/** What the last evaluation said of an alias for a task, in a sentence, or that there was none. */
export function evaluationText(task: TaskSetting, alias: string): string {
  const result = task.evaluations[alias];
  if (!result) {
    return "Never evaluated on your labels. The evaluation (Feed → Label a sample, then eval_ranking, runbook 12.2) is what says whether it judges as well as the current model.";
  }
  const when = formatInstant(result.ran_at);
  if (result.decision === "may_replace") {
    return `Evaluated ${when} on ${result.cases} labelled postings: it may replace the current model (no drop larger than ${result.max_drop} on any measure).`;
  }
  return `Evaluated ${when} on ${result.cases} labelled postings: keep the current model. A drop larger than ${result.max_drop} could not be ruled out on ${result.undecided.join(", ")}.`;
}

/** How a model call ended, in words. */
export const OUTCOME_LABELS: Record<string, string> = {
  ok: "Answered",
  refused: "Refused by the model",
  truncated: "Cut off at the token limit",
  invalid: "Answer did not match the schema",
  error: "Gateway or network error",
  duplicate: "Answered twice",
  unavailable: "No gateway configured",
  over_budget: "Daily limit reached",
  denied: "Not available to this account",
  paused: "Paused by the owner",
};

// Gateway errors that no retry fixes, by the cause the API records after the status
// ("http_400_credit_balance_too_low"). Every call fails until a person acts.
const ERROR_HINTS: Record<string, string> = {
  credit_balance_too_low:
    "The Anthropic account has no credit left, so every model call fails. Buy credit in the Anthropic Console. Postings waiting to be judged stay in line; a CV or letter asked for meanwhile has to be asked for again.",
  budget_exceeded:
    "The worker's key has spent its budget on the gateway, so every model call fails until the budget resets or is raised (runbook 7.3).",
  authentication_error: "The gateway refused the worker's key: check LLM_GATEWAY_KEY (runbook 7.3).",
};

/** What a person can do about a call's error, when the error is one no retry fixes. */
export function errorHint(error: string): string | null {
  if (error === "over_task_limit") {
    return "This task had used its own daily limit for calls of this kind, so this one was not sent. What it was for waits for the next day; the owner can change the limit on the AI usage page.";
  }
  const cause = /^http_\d{3}_(\w+)$/.exec(error)?.[1];
  return (cause && ERROR_HINTS[cause]) || null;
}

/** Who starts the work a call is for. Each task has a daily limit of its own for each. */
export const ORIGIN_LABELS = {
  automatic: "On a schedule",
  asked: "When you ask",
} as const;

export function originLabel(origin: string): string {
  return ORIGIN_LABELS[origin as keyof typeof ORIGIN_LABELS] ?? origin;
}

/** A task's use of its own daily limit: "38 of 40", or "38, no limit of its own". */
export function perDayText({ limit, used }: { limit: number | null; used: number }): string {
  return limit === null ? `${used}, no limit of its own` : `${used} of ${limit}`;
}

export type Kept = { kept: number; scheduled: number } | { unlimited: string[] };

/** How many of the account's daily calls the schedule can never use, from each task's own
 * limit on scheduled calls. When a task that runs on a schedule has no such limit, the schedule
 * can use every call: the labels of those tasks come back instead. */
export function keptForAsked(
  daily: number,
  tasks: { label: string; per_day: { origin: string; limit: number | null }[] }[],
): Kept {
  const unlimited: string[] = [];
  let scheduled = 0;
  for (const task of tasks) {
    for (const entry of task.per_day) {
      if (entry.origin !== "automatic") continue;
      if (entry.limit === null) unlimited.push(task.label);
      else scheduled += entry.limit;
    }
  }
  if (unlimited.length) return { unlimited };
  return { kept: Math.max(0, daily - scheduled), scheduled };
}

/** The same, in a sentence. */
export function keptText(daily: number, kept: Kept): string {
  if ("unlimited" in kept) {
    return `${kept.unlimited.join(", ")} ${kept.unlimited.length === 1 ? "has" : "have"} no limit of ${kept.unlimited.length === 1 ? "its" : "their"} own on a schedule, so the schedule can use all ${daily} calls and leave none for what you ask.`;
  }
  if (kept.kept === 0) {
    return `The schedule's own limits add up to ${kept.scheduled}, the whole of the ${daily} calls: none is kept for what you ask.`;
  }
  return `The schedule's own limits add up to ${kept.scheduled} of the ${daily} calls, so at least ${kept.kept} are kept for what you ask: an application's analysis, a CV, a letter.`;
}

/** Dollars from a decimal the API sends as a string. Small amounts keep their cents' cents. */
export function usd(value: string | number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const amount = Number(value);
  const digits = amount !== 0 && Math.abs(amount) < 1 ? 4 : 2;
  return `US$ ${amount.toFixed(digits)}`;
}

export function tokens(count: number): string {
  if (count >= 1_000_000) return `${(count / 1_000_000).toFixed(1)}M`;
  if (count >= 1_000) return `${(count / 1_000).toFixed(1)}k`;
  return String(count);
}

export function percent(rate: number | null | undefined): string {
  return rate === null || rate === undefined ? "—" : `${Math.round(rate * 100)}%`;
}

export function seconds(ms: number | null | undefined): string {
  return ms === null || ms === undefined ? "—" : `${(ms / 1000).toFixed(1)} s`;
}

/** A day from the API ("2026-12-02") as a short date, read in the person's own calendar. */
export function shortDay(day: string): string {
  const [year = 1970, month = 1, date = 1] = day.split("-").map(Number);
  return new Date(year, month - 1, date).toLocaleDateString("en-CA", { month: "short", day: "numeric" });
}

/** Why a call failed or was not sent, in words; an unknown reason is shown as recorded. */
const REASON_LABELS: Record<string, string> = {
  over_budget: "The day's limit of calls was reached",
  over_task_limit: "The task's own daily limit was reached",
  paused: "The task was paused",
  denied: "Not available to this account",
  no_gateway: "No gateway configured",
  schema: "The answer did not match the schema",
  timeout: "The gateway took too long",
};

// The gateway's refusals, by the cause recorded after the status ("http_400_credit_…").
const GATEWAY_CAUSES: Record<string, string> = {
  credit_balance_too_low: "The Anthropic account had no credit left",
  budget_exceeded: "The worker's key had spent its budget",
  rate_limit_error: "The gateway asked for fewer calls at once",
  authentication_error: "The gateway refused the worker's key",
};

export function reasonLabel(reason: string): string {
  const known = REASON_LABELS[reason];
  if (known) return known;
  const gateway = /^http_(\d{3})(?:_(\w+))?$/.exec(reason);
  if (gateway) {
    const [, status, cause] = gateway;
    return (cause && GATEWAY_CAUSES[cause]) || `The gateway answered with an error (HTTP ${status})`;
  }
  return reason;
}

/** A figure beside the same figure for the days before, in words: "up 12% on the 7 days
 * before". ``points`` compares two shares by their difference, not by a ratio of ratios. */
export function compared(current: number, previous: number, days: number, points = false): string {
  const before = `the ${days} days before`;
  if (points) {
    const difference = Math.round((current - previous) * 100);
    if (difference === 0) return `the same as ${before}`;
    return `${difference > 0 ? "up" : "down"} ${Math.abs(difference)} points on ${before}`;
  }
  if (previous === 0) return current === 0 ? `none ${before} either` : `none ${before}`;
  const change = Math.round(((current - previous) / previous) * 100);
  if (change === 0) return `the same as ${before}`;
  return `${change > 0 ? "up" : "down"} ${Math.abs(change)}% on ${before}`;
}
