/** Made-up model usage, shaped as /api/ai answers. */

export function totals(overrides: Record<string, unknown> = {}) {
  return {
    calls: 0,
    billed: 0,
    answered: 0,
    failed: 0,
    not_sent: 0,
    by_outcome: {},
    errors: {},
    input_tokens: 0,
    output_tokens: 0,
    cache_read_tokens: 0,
    cache_write_tokens: 0,
    cost_usd: "0",
    cache_hit_rate: null,
    cost_per_answer: null,
    average_latency_ms: null,
    last_call_at: null,
    ...overrides,
  };
}

export function aiTask(overrides: Record<string, unknown> = {}) {
  return {
    name: "fit-judge",
    label: "Judging a posting against your experience",
    purpose: "Gives a verdict on each requirement.",
    operations: ["ranking.rank"],
    configurable: true,
    alias: "fit-judge",
    model: "claude-opus-5-5",
    effort: "medium",
    paused: false,
    per_day: [
      { origin: "automatic", limit: null, used: 0 },
      { origin: "asked", limit: null, used: 0 },
    ],
    last_day: totals(),
    last_month: totals(),
    ...overrides,
  };
}

export function overview(overrides: Record<string, unknown> = {}) {
  return {
    now: "2026-12-02T15:00:00Z",
    last_day: totals(),
    limits: { daily_calls: 100, daily_calls_used: 0, judged_per_day: 20 },
    tasks: [aiTask()],
    budget: null,
    can_configure: false,
    ...overrides,
  };
}

function group(key: string, label: string, overrides: Record<string, unknown> = {}) {
  return {
    key,
    label,
    calls: 0,
    billed: 0,
    answered: 0,
    failed: 0,
    not_sent: 0,
    input_tokens: 0,
    output_tokens: 0,
    cache_read_tokens: 0,
    cache_write_tokens: 0,
    cost_usd: "0",
    ...overrides,
  };
}

/** Made-up dashboard figures, shaped as /api/ai/dashboard answers. */
export function dashboard(overrides: Record<string, unknown> = {}) {
  const hours = Array.from({ length: 24 }, (_, hour) => ({
    hour,
    automatic: hour === 7 ? 40 : 0,
    asked: hour === 21 ? 6 : 0,
  }));
  return {
    days: 30,
    first_day: "2026-11-03",
    last_day: "2026-12-02",
    totals: totals({ calls: 60, billed: 46, answered: 44, failed: 2, not_sent: 14, cost_usd: "3.00", cost_per_answer: "0.068", cache_hit_rate: 0.5, errors: { over_task_limit: 14, cyber: 2 } }),
    previous: totals({ calls: 40, billed: 40, answered: 40, cost_usd: "2.00", cost_per_answer: "0.05", cache_hit_rate: 0.4 }),
    month: { cost_usd: "1.20", projected_usd: "18.60", day: 2, days_in_month: 31 },
    daily: [
      { day: "2026-12-01", automatic_calls: 20, asked_calls: 2, automatic_cost_usd: "1.00", asked_cost_usd: "0.50" },
      { day: "2026-12-02", automatic_calls: 20, asked_calls: 4, automatic_cost_usd: "0.75", asked_cost_usd: "0.75" },
    ],
    hours,
    groups: {
      task: [
        group("fit-judge", "Judging a posting against your experience", { calls: 40, answered: 38, cost_usd: "2.00" }),
        group("writer", "Writing CV lines and cover letters", { calls: 6, answered: 6, cost_usd: "1.00" }),
      ],
      model: [group("claude-opus-5-5", "claude-opus-5-5", { calls: 46, answered: 44, cost_usd: "3.00" })],
      work: [group("feed", "The feed: reading, ordering and judging postings", { calls: 40, cost_usd: "2.00" })],
      origin: [
        group("automatic", "On a schedule", { calls: 54, cost_usd: "1.75" }),
        group("asked", "When you ask", { calls: 6, cost_usd: "1.25" }),
      ],
    },
    ...overrides,
  };
}
