# Mistral trial: routing, usage audit, bake-off and setup fixes

Sources: `docs/trials/mistral-routing.md` (routing rows), `docs/trials/mistral-research.md` (account limits, prices), `docs/trials/usage-audit.md` (Sonnet/Opus cost per role), `docs/trials/bakeoff-result.md` (Large 4 runs). This report reads measured values only. No real model call was made for this document.

## Routing table

Per-role and tier rows from `docs/trials/mistral-routing.md`. Units: max-price in USD, time-limit in seconds, max-turns in assistant turns.

| role | tier | model | reasoning | max-turns | max-price | time-limit |
|---|---|---|---|---|---|---|
| dev | 2 | mistral-large-4-0 | medium | 40 | 0.50 | 900 |
| final-docs | n/a | mistral-large-4-0 | low | 25 | 0.30 | 600 |
| plan-reviewer | n/a | mistral-large-4-0 | medium | 15 | 0.20 | 400 |
| fix-plan | n/a | mistral-large-4-0 | medium | 30 | 0.40 | 900 |
| plan-fix | n/a | mistral-large-4-0 | medium | 30 | 0.40 | 900 |
| usage-limit fallback | n/a | mistral-large-4-0 | same as the role it replaces | same as the role it replaces | same as the role it replaces | same as the role it replaces |

Basis: dev tier 2 limits come from the measured Large 4 runs (33 steps and 296 s on the second run; 45 steps at the cap on the first; about $0.10 to $0.16 per run). The routing source ties the first run to pr-findings task-1; the bake-off source ties neither run to a named task, and run 2 has no task name recorded. The other limits are first defaults, to be confirmed or changed by the first live runs. The usage-limit fallback row names no replaced role in its source, so it copies the values of the role it replaces; that role is not identified.

Account limits per model (from `docs/trials/mistral-research.md`, measured 2026-11-30):

| model | tokens/min | requests/min | monthly quota |
|---|---|---|---|
| mistral-large-4-0 | 1,000,000 | 2,000 | resets on the 1st; amount not recorded |
| zai-glm-5-3 | 1,000,000 | 2,000 | resets on the 1st; amount not recorded |
| deepseek-v4-1-flash-1017 | 10,000,000 | 1,333 | resets on the 1st; amount not recorded |

Large 4 also allows about ten parallel 100k-token sessions per minute within its limit.

## Usage audit

Summary of `docs/trials/usage-audit.md`: Sonnet/Opus sessions in the retro-m25 metric families, 1650 unique session rows, $21.64 total. Sonnet rows total $13.733, 63.5% of the total. Script steps cost $0.

| place (Sonnet/Opus selected) | role / model | cost USD | cost share | recommendation |
|---|---|---|---|---|
| Architect first plan (default Sonnet) | architect / sonnet | 5.703 | 26.3% | Stay on Claude: plans drive all later work |
| Architect Opus rerun after Sonnet ESCALATE | architect / opus | not measured here (4 across all `.work`, $6.23) | 0% here | Fallback only |
| E1 ladder dev and owner_sonnet dev | dev / sonnet | 5.619 | 26.0% | Fallback only: Haiku first, Sonnet on E1 escalation |
| E1 reviewer (Sonnet) | reviewer / sonnet | 0.781 | 3.6% | Fallback only |
| Arch auditor (Sonnet first pass) | arch-auditor / sonnet | 0.984 | 4.5% | Stay on Claude |
| Sec auditor (Sonnet first pass) | sec-auditor / sonnet | 0.646 | 3.0% | Stay on Claude |
| Auditor Opus rerun (effort high / ESCALATE) | arch/sec-auditor / opus | not measured | 0% | Fallback only |
| Merger fix (Sonnet, explicit) | merger / sonnet | not measured here (6 across all `.work`, $1.03) | 0% here | Fallback only |

Not Sonnet/Opus, defaults to Haiku: plan-reviewer, final-docs, fix-plan (per-step model not verified). Haiku reference: dev/haiku 289 sessions, $4.94 (22.8%); reviewer/haiku 174 sessions, $2.64 (12.2%).

No Mistral quality data is in the tree, so no row is marked "move to Mistral". The E1 and owner_sonnet dev rows cannot be split because the metrics rows lack a `why` field.

## Bake-off

Result of the Large 4 validation (`docs/trials/bakeoff-result.md`, task-7). Scope: `mistral-large-4-0` only; owner decision 2026-12-01. Figures are copied from earlier measured runs. Cells marked "not measured" were not recorded.

| run | model | gate pass | reviewer verdict | tokens | cost | time | steps | denied tool calls | failed tool calls | files read |
|---|---|---|---|---|---|---|---|---|---|---|
| 1: pr-findings task-1 | mistral-large-4-0 | yes (tests pass) | not recorded | not measured | about $0.163 | 196 s | 45 (step cap) | 20 of 50 shell calls | not measured | not measured |
| 2: task not named in measured values | mistral-large-4-0 | yes (102 tests pass) | not recorded | not measured | about $0.104 | 296 s | 33 | 10 shell calls | not measured | not measured |
| none | Small 4 | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded |
| none | GLM 5.3 | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded |
| none | GLM 5.3 Flash | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded |
| none | DeepSeek V4.1 Flash 1017 | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded |
| none | OCR 4.1 | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded | no run recorded |

Rows for the other non-retiring candidates hold no bake-off run in the tree. No candidate is dropped (`docs/trials/mistral-research.md`: retirement none for each candidate).

Comparison: the same task on Claude Haiku took two dev sessions, 33 turns, 66 s, about $0.022. Large 4 costs about seven times Haiku on this easy task and about 31 percent of Sonnet 5.5 on the same tokens.

Verdict: Large 4 is kept for dev tier 2, final-docs, plan review and fix-plan, and as the usage-limit fallback. It is not used where Haiku works.

## Setup fixes

Each fix with the journal evidence recorded in `docs/trials/bakeoff-result.md`:

- Bash permission set to `always`. Evidence: the vibe approval layer denied 20 of 50 shell calls in run 1.
- `include_project_context` set to false. Evidence: project context was not needed for the task.
- Hook deny for calls outside the job. Evidence (one run only): keeps reads inside the worktree; `outside_workdir` deny refused outside reads and writes in the research run.
- Read-only `--add-dir` for the practices folder. Evidence: the model reads the rules and cannot write them.
- Stop rule added to the brief. Evidence: the step cap was reached in run 1 (45 steps).
- `lp` named in the brief. Evidence: run 2 made 0 lp calls before the fix.

DROPPED: none
