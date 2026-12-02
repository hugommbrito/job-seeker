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
