# L125: failed Vibe runs of batch backlog-auto-20261226-020024

Question: which Vibe dev runs of batch `backlog-auto-20261226-020024` failed, what each cost in time, and what caused it.

Result: all five failed runs have a cause in the logs. None is `not recoverable`. Total time lost in the Vibe runs: 1147.0 s (about 19 min). The time spent in the Claude rerun after each failure is not in the fallback event and is not counted.

## Inspected

- `.work/backlog-auto-20261226-020024/phases/*/orch.jsonl`: the `provider_fallback` events (5 of them), the `dispatch` and `report` rows of the same dispatch ids.
- `.work/backlog-auto-20261226-020024/phases/*/vibe-refusals.jsonl`: the refused tool calls of the two `blocked` runs (phases 02, 03, 04).
- `turns <=` lines of the task files that the failed runs ran on.
- Code, by symbol: `PROVIDER_ROUTES` and `VIBE_*` settings (`configuration/literals.py`), `run` and `_early_result` (`provider_vibe.py`), `stop_reason` and `_same_rule_rows` (`vibe_log.py`), the cd rules and `cd_reason` (`vibe_cd.py`), `render_task` (`plan_derive.py`).

## Failed runs

Each row is one `provider_fallback` event. The dispatch id is the id of the run in `orch.jsonl`.

| # | Phase | Dispatch | Task | Kind | Seconds lost | Cause |
|---|-------|----------|------|------|--------------|-------|
| 1 | 01-checks-review | a226 | task-7 | turn_cap | 289.7 | Turn cap, see A |
| 2 | 02-cleanup | a358 | task-20 | blocked | 143.6 | Repeated refused cd, see B |
| 3 | 03-names-lines | a101 | task-6 | blocked | 26.0 | Refused cd and redirect outside the worktree, see B |
| 4 | 04-public-docs | a11 | task-7 | turn_cap | 571.0 | Turn cap, see A |
| 5 | 04-public-docs | a332 | task-12 | blocked | 116.7 | Refused recursive grep, see B |

Sum of the seconds: 1147.0.

Error text (exact, shortest decisive part):

- turn_cap: `vibe ended without a final answer (the time limit came at the turn cap)`
- blocked: `vibe blocked: 2 tool calls were refused by the same rule and not run`

## A. Turn cap (runs 1 and 4)

Setting that ends the run: the `dev` row of `PROVIDER_ROUTES` (`configuration/literals.py`) gives `max_turns` 60 and `time_limit` 1500 s. `run` passes `--max-turns` from the route row (`provider_vibe.py`), not from the brief.

Classification: `_early_result` maps a vibe exit code 3 (`TIME_LIMIT_EXIT`) to the turn-cap error when the steps of the run reach the route `max_turns`. That is why the error says "the time limit came at the turn cap" although the run stopped at 290 s and 571 s, far below the 1500 s time limit.

Brief text: the task file line `turns <= N` is written by `render_task` (`plan_derive.py`). The number is text for the model. Vibe does not read it. The brief values of the two runs were 35 (run 1, task-7) and 35 (run 4, task-7). The route cap of 60 is the one that stops the run.

Proposed change: pass the brief `turns` value to the vibe run as `--max-turns` (the smaller of brief and route row), or make the dev route cap and the brief value the same number. Until then the brief value is advisory only for vibe.

## B. Refused tool calls (runs 2, 3 and 5)

Guard text: `cd_reason` (`vibe_cd.py`) refuses a `cd` out of the job worktree with `leaves the job worktree ...; work inside the worktree; name files there with relative paths`. The guard also refuses a grep with a recursive option, which a headless run cannot approve.

Run 2 (a358): the model ran `cd` into the stage scratch folder above the worktree, then `cd` to the main checkout. Both leave the worktree. `_same_rule_rows` counts two refusals of one rule and `stop_reason` stops the run as `blocked` (`vibe_log.py`).

Run 3 (a101): the model ran `cd` to the main checkout, then wrote a redirect to `/tmp/...`. Both are outside the worktree. Same stop.

Run 5 (a332): the model ran `grep -n` and `grep -rn` with a recursive option over the worktree. The recursive grep needs an approval, so it is refused twice and the run stops.

Proposed change: name the worktree and the scratch folder as allowed paths in the Vibe prompt, and say that recursive grep is refused, so the model does not try it. Also: `stop_reason` stops after two refusals of one rule, which is a low limit for a model that retries a form of the same call. Raise it only with the owner's decision.

## Later batches

Counted from the same sources: `provider_fallback` events, Vibe `session` rows and `vibe-refusals.jsonl`. The prompt sentence that says to use no `cd` landed with the merge of batch `20261228-015606`.

| Batch | Vibe sessions | Failed | Time lost (s) | Causes | Refused `cd` calls |
|---|---|---|---|---|---|
| 20261226-020024 | 36 | 5 | 1147.0 | 3 blocked, 2 turn_cap | 6 |
| 20261227-043626 | 34 | 1 | 575.6 | 1 turn_cap | 1 |
| 20261227-194836 | 27 | 0 | 0.0 | none | 0 |
| 20261228-015606 | 35 | 2 | 702.3 | 2 blocked | 4 |
| 20261228-184133 | 21 | 1 | 384.7 | 1 blocked | 3 |
| 20261229-183717 | 6 | 0 | 0.0 | none | 0 |
| 20261229-230008 | 9 | 0 | 0.0 | none | 0 |

Result: fewer failures and less time lost than batch `20261226-020024` in every later batch. No refused `cd` call in the last batch, the one that surely ran with the new sentence. It had 9 Vibe sessions, too few to prove that the sentence is the cause.

Turn cap: the dev cap stays at 60 turns. The error now names the turn cap, never the time limit. No run of the last five batches reached the cap, and the longest dev run of 2026-12-28 to 2026-12-30 took 54 turns.

## Filed

Two further confirmed causes are filed with `cs-backlog add`: the brief `turns` value not reaching the vibe cap (A), and the two-refusal stop rule (B).
