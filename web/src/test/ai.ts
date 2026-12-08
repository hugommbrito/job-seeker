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
