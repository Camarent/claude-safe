# Later-clear-14: pipeline measure and lines closed without code

Scope: the "Pipeline measure" line of the later.md feedback (2026-12-15) and the lines closed without code. Measured data is from the work folder `.work/` of the main checkout.

## Sources

- Before later-clear-7: `later-clear-5` and `later-clear-6`, the two newest earlier stages with metrics that ran more than one plan wave. Files: `.work/<stage>/metrics.jsonl`, `.work/<stage>/orch.jsonl`, `.work/<stage>/TASKS.md`.
- After later-clear-7: `later-clear-12` and `later-clear-13`. `later-clear-12` ran in three phases; its per-phase files are `.work/later-clear-12/phases/<phase>/metrics.jsonl`, `orch.jsonl` and `TASKS.md` (phases `01-pins-e2e-accept`, `02-heavy-gate`, `03-finish`). Its stage-level `metrics.jsonl` holds no wave records (plan, plan-fix, context fallback, fixer_run and phase-size lines only), so the wave data comes from the phases.

## Task and wave count per stage

- later-clear-5: 15 tasks, 5 plan waves (TASKS.md).
- later-clear-6: 3 tasks, 2 plan waves.
- later-clear-12: 9 tasks, 7 plan waves (phases 4+4+1 tasks, 3+3+1 waves).
- later-clear-13: 11 tasks, 6 plan waves.

Plan waves are the distinct wave numbers in each TASKS.md Graph. The `wave` field of a metrics record is the driver's wave counter, not a plan wave; it restarts at 1 on each driver pass.

## How each number was computed

- Wall time: sum of `seconds_wall` over the `wave` records of the unit (stage, or phase). Passes are summed; each pass starts when the counter restarts at 1.
- Span: last minus first `wave` timestamp of the unit. It includes gaps between passes, so it is larger than the wall sum.
- Cost: sum of `cost_usd` over the `wave` records.
- Test load: count and sum of `seconds` over the `gate_cmd` records, by `kind` (task, merge, full).
- Sessions: count of `session` records.
- The `total` records are not used. Their session counts run cumulative over the file, and their `seconds` sums per-session time, which overlaps parallel sessions; for later-clear-13 that sum (8199 s) exceeds the wave wall sum (5435 s).

## Measured values

| Unit | Group | Tasks | Plan waves | Wave records | Wall s | Span s | Cost $ | Gate runs (task/merge/full) | Gate s | Sessions |
|---|---|---|---|---|---|---|---|---|---|---|
| later-clear-5 | before | 15 | 5 | 163 | 5489 | 7175 | 2.33 | 160 (120/28/12) | 896 | 246 |
| later-clear-6 | before | 3 | 2 | 45 | 2211 | 2513 | 0.51 | 32 (12/8/12) | 442 | 58 |
| later-clear-12 (3 phases) | after | 9 | 7 | 146 (39+74+33) | 5657 | 5910 | 1.15 | 98 (52/28/18) | 962 | 157 |
| later-clear-13 | after | 11 | 6 | 113 | 5435 | 5498 | 2.74 | 106 (76/24/6) | 608 | 167 |

Derived per unit:

| Unit | Wall s per task | Wall s per plan wave | Tasks per plan wave | Gate s per task | Gate runs per task |
|---|---|---|---|---|---|
| later-clear-5 | 366 | 1098 | 3.0 | 60 | 10.7 |
| later-clear-6 | 737 | 1105 | 1.5 | 147 | 10.7 |
| later-clear-12 | 629 | 808 | 1.3 | 107 | 10.9 |
| later-clear-13 | 494 | 906 | 1.8 | 55 | 9.6 |

Per group (before = later-clear-5 and -6; after = later-clear-12 and -13):

- Before: 18 tasks, 7 plan waves, wall 7700 s (428 s per task), tasks per plan wave 2.6, gate 1338 s (74 s per task), gate runs 10.7 per task.
- After: 20 tasks, 13 plan waves, wall 11092 s (555 s per task), tasks per plan wave 1.5, gate 1570 s (79 s per task), gate runs 10.2 per task.

## Merge conflicts

No metrics field records merge conflicts, and no `orch.jsonl` event names one. The count is not recoverable. Proxies only, from `orch.jsonl`:

- `retry_refresh` (a retry that rebased the task branch): before 1 (later-clear-5), after 0.
- `ask` (a stop for the lead): before 4 (later-clear-5: 3, later-clear-6: 1), after 2 (later-clear-12, phase 02-heavy-gate; the stage retro names both as ask_main stops).

These proxies do not count conflicts. They are not evidence about conflicts.

## Verdict on the parallel-hint change

The data cannot support a verdict on the parallel-hint change. Reasons:

1. No record counts parallel hints per plan. `parallel` has no match in `plan-context.md` of the four stages, and no match in `plan-review.md` of later-clear-12 or later-clear-13.
2. Merge conflicts are not recorded (see above).
3. Two stages on each side, with 3 to 15 tasks per stage. Wall time per task ranges from 366 to 737 s within the before group alone, so the spread is larger than the gap between groups.
4. Wall time and gate time depend on plan content. The hint is a planner warning and changes no run.

One observed fact: tasks per plan wave fell from 2.6 (before) to 1.5 (after). The hint aimed at more parallel work, so this runs against its aim. Plan content can cause it; this data cannot separate the two. A verdict needs a per-plan count of emitted parallel hints and a merge-conflict field in the stage metrics.

## Numbers that are gone or incomplete

- later-clear-12 stage-level metrics hold no wave records and no stage `total` record. Cause: the stage ran in three phases, and each phase wrote its own metrics. The phase files hold the numbers used above.
- later-clear-6 has a first pass of 13 wave records with no `total` record. Cause: that pass ended without writing a total. Its wave records are included in the sums above.
- Merge-conflict counts: not recoverable. Cause: no metrics writer records a conflict count.
- Parallel-hint counts: not recoverable. Cause: no record of hints emitted per plan.

Recheck: `jq -s '[.[]|select(.ev=="wave")|.seconds_wall//0]|add' .work/later-clear-13/metrics.jsonl` gives 5434.8. The gate seconds of later-clear-12 are the sum of `gate_cmd` `seconds` over the three phase `metrics.jsonl` files: 282 + 341 + 339 = 962.

## Closed without code

- Dev rework prompt names the valid verdict words: already handled. `prompt_for` in the `briefs` module passes the role's allowed words (the `ROLES` entry joined by `|`) to `tail`, which writes `VERDICT: <words>` into the report instruction. `prompt_for` builds both the first dev run and the rework run; the dispatch step `steps_dispatch` passes the rework file (`None` on the first run). For an unclear report on a retry, `missing_note` in the `verdicts` module also names the words.
- Kept host config templates: already declared. The `release` section key `host_template` (`RELEASE_HOST_TEMPLATE`, read by `release_entries` in the `configuration.release` module; default `RELEASE_DEFAULT_HOST_TEMPLATE`, empty, rule off). `new_template_keys` in the `release_files` module finds the new keys, and `_deploy_lines` in the `pr_release` module reports each one as a `deploy-keys:` line. The plan-time question is added by another task of this stage.
