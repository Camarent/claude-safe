# Mistral routing per role and tier

Units: max-price in USD, time-limit in seconds, max-turns in assistant turns.

| role | tier | model | reasoning | max-turns | max-price | time-limit |
|---|---|---|---|---|---|---|
| dev | 2 | mistral-large-4-0 | medium | 60 | 1.00 | 1500 |
| final-docs | n/a | mistral-large-4-0 | low | 70 | 1.00 | 1500 |
| plan-reviewer | n/a | mistral-large-4-0 | medium | 25 | 0.40 | 600 |
| fix-plan | n/a | mistral-large-4-0 | medium | 45 | 0.80 | 1500 |
| plan-fix | n/a | mistral-large-4-0 | medium | 45 | 0.80 | 1500 |
| usage-limit fallback | n/a | mistral-large-4-0 | same as the role it replaces | same as the role it replaces | same as the role it replaces | same as the role it replaces |

The final-docs cap rose from 40 to 70 turns because 9 of 17 runs hit 40 (successful runs: median 33, max 39); price and time follow so the new turns are not cut short.

Basis:
- dev tier 2 limits come from the measured pr-findings task-1 runs: 33 steps and 296 s on the second run, 45 steps at the cap on the first, about $0.10 to $0.16 per run.
- The other limits are first defaults. All limits are loose safety nets (about 1.5 to 2 times what the measured runs needed), not budgets: a run that hits a cap is a finding to read, not a reason to tighten (owner 2026-12-01).
- The usage-limit fallback row names no replaced role in the source values, so it copies the table's values for the role it replaces, as stated; the replaced role is not identified here.

## Sources

- https://docs.mistral.ai/inference/pricing: price per token for each model.
- https://docs.mistral.ai/getting-started/models: model lifecycle and model names.
- https://docs.mistral.ai/vibe/code/safety-approvals-permissions: approvals and outside_workdir settings.
- https://docs.mistral.ai/vibe/code/cli/hooks: hooks.
- https://docs.mistral.ai/deployment/ai-studio/tier: rate limits per tier.

## Limits

Large 4 allows 1,000,000 tokens and 2,000 requests per minute (measured 2026-11-30), a monthly quota that resets on the 1st, and about ten parallel 100k-token sessions per minute within the limit.
