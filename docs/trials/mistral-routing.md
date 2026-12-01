# Mistral routing per role and tier

Units: max-price in USD, time-limit in seconds, max-turns in assistant turns.

| role | tier | model | reasoning | max-turns | max-price | time-limit |
|---|---|---|---|---|---|---|
| dev | 2 | mistral-large-4-0 | medium | 40 | 0.50 | 900 |
| final-docs | n/a | mistral-large-4-0 | low | 25 | 0.30 | 600 |
| plan-reviewer | n/a | mistral-large-4-0 | medium | 15 | 0.20 | 400 |
| fix-plan | n/a | mistral-large-4-0 | medium | 30 | 0.40 | 900 |
| plan-fix | n/a | mistral-large-4-0 | medium | 30 | 0.40 | 900 |
| usage-limit fallback | n/a | mistral-large-4-0 | same as the role it replaces | same as the role it replaces | same as the role it replaces | same as the role it replaces |

Basis:
- dev tier 2 limits come from the measured pr-findings task-1 runs: 33 steps and 296 s on the second run, 45 steps at the cap on the first, about $0.10 to $0.16 per run.
- The other limits are first defaults. The first live runs confirm or change them.
- The usage-limit fallback row names no replaced role in the source values, so it copies the table's values for the role it replaces, as stated; the replaced role is not identified here.

## Sources

- https://docs.mistral.ai/inference/pricing: price per token for each model.
- https://docs.mistral.ai/getting-started/models: model lifecycle and model names.
- https://docs.mistral.ai/vibe/code/safety-approvals-permissions: approvals and outside_workdir settings.
- https://docs.mistral.ai/vibe/code/cli/hooks: hooks.
- https://docs.mistral.ai/deployment/ai-studio/tier: rate limits per tier.

## Limits

Large 4 allows 1,000,000 tokens and 2,000 requests per minute (measured 2026-11-30), a monthly quota that resets on the 1st, and about ten parallel 100k-token sessions per minute within the limit.
