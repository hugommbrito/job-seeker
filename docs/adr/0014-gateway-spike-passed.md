# 0014. The gateway spike passed: the worker stays on LiteLLM's Anthropic endpoint

2026-11-29. Accepted. Follows up [ADR 0008](0008-model-gateway-calls-and-keys.md), whose
deployment part was Proposed until the spike of the implementation plan, section 3.4, had run
against a real gateway.

## Context

ADR 0008 left one question open: whether LiteLLM's Anthropic-format endpoint passes through what
the app relies on. If it did not, the worker was to move to LiteLLM's pass-through route and ask
for model ids instead of aliases.

`manage.py llm_spike` ran on the deployed worker on 2026-11-29, against LiteLLM 1.108.5 at
`http://litellm:4000`, with the worker's budget-capped key and the `extractor` alias. It made
five requests to `/v1/messages`, all answered 200:

| Check | Result |
| --- | --- |
| Structured output | PASS, `stop_reason=end_turn` |
| Prompt caching | PASS, `cache_read_input_tokens=[0, 20273]`: the second call read the prefix the first wrote |
| Adaptive thinking with effort | PASS, `stop_reason=end_turn`, a thinking block returned |
| Refusal fallbacks (not gating) | PASS, the request with the beta and `fallbacks` was accepted |

## Decision

- **The worker keeps calling the Anthropic-format endpoint with aliases.** `LLM_GATEWAY_URL` is
  `http://litellm:4000` and the `LLM_MODEL_*` variables stay unset. The pass-through route is
  not needed.
- **The deployment part of ADR 0008 is accepted**, with the keys as ADR 0013 left them.
- **Refusal fallbacks may be turned on** with `LLM_REFUSAL_FALLBACKS=1`: the reason ADR 0008
  gave for keeping them off is gone. The variable is the operator's to set.

## Consequences

- The gateway accepts the API version and the bearer key the SDK sends, and forwards
  `output_config`, `cache_control` and adaptive thinking unchanged.
- The spike shows that the gateway accepts a request that asks for fallbacks. Nothing refused
  during it, so an answer that was actually rerouted has not been seen through the gateway. A
  refusal that is not rerouted is still recorded as a failure (rule 8).
- The result holds for this LiteLLM release. Run the spike again after changing the gateway's
  image or the model behind an alias.
