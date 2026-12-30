# Plan review: second-model check with one fix round

Read when changing plan review, its settings, or the plan-reviewer agent. Decision record for stage pipeline-efficiency/phases/07-plan-review.

## What is reviewed

Four review points. Each runs once per plan, after the plan check passes.

| Point | Kind | Model setting | Notes |
|---|---|---|---|
| Phase plan (big feature, `Plan.md` exists) | `phase` | `PLAN_REVIEW_MODEL_LIGHT` (Haiku) | Checks the phase plan against the request. |
| Task plan (each normal phase) | `task` | `PLAN_REVIEW_MODEL_LIGHT` (Haiku) | Checks each goal item has a task, each task has a `Test:` line, and `Depends:` is present. |
| Last phase cover (open phase before the finish phase) | `cover` | `PLAN_REVIEW_MODEL_HEAVY` (Sonnet) | Checks coverage and the task count limit (see below). |
| One-phase feature (one stage, no `Plan.md`) | `single` | `PLAN_REVIEW_MODEL_LIGHT` (Haiku) when task count is at most `PLAN_REVIEW_SMALL_MAX_TASKS`, else `PLAN_REVIEW_MODEL_HEAVY` (Sonnet) | Small features stay cheap. |

The task-plan review also compares each task's `Test:` line with the usage of the gate script it calls (`gate_usage`), and checks each `UI:` flag against the touched UI paths and the task title. The reviewer names each mismatch as a GAP.

## Why a second model

The architect misses items from the prompt. A second reviewer model reads the request and the plan with fresh context and lists each gap.

## Why one fix round and no re-review

- One fix round bounds cost: at most one reviewer call and one architect fix call per review point.
- Gaps still named after the fix round get one step for just these gaps (setting `plan_gap_fix`): the architect closes them and changes nothing else, then the reviewer checks only them. `cs-plan check` gives no `repeat-gap:` error during that step. So a big plan with a few real gaps does not run the whole planner again.
- Each fix round is followed by a re-review (a new dispatch of the same kind and model); the verdict and gaps come from the last review. Gaps that remain after the last round are printed and logged (`plan-review-gaps.md` in the phase folder for task-plan review). The run continues; the lead sees the gaps.
- The plan check still runs after the fix, so structural errors are still caught.

## Blocking rule (last-phase cover only)

The cover review returns `BLOCKED` when:

    current_tasks + gap_tasks > max_tasks + PLAN_EXTRA_TASKS_ALLOWED

- `current_tasks` is the task count of the last phase.
- `gap_tasks` comes from the report line `GAP-TASKS: <n>`. If that line is missing, the count of `GAP:` lines is used.
- `max_tasks` is the project limit (key `max_tasks` in `defaults.py`). It has no new setting.
- Equal to the limit plus extra is not blocked. One more task is blocked.

A `BLOCKED` result stops the feature with the message `plan-review BLOCKED: another phase needed`. The lead decides.

## Variant check (every review kind)

`VARIANT_CHECK` in the review brief (`build_prompt`) asks the reviewer to list, from the code, every existing user-facing variant of a path that a task or phase replaces or moves from the user to the server: option, flag, setting, input form or command form. Variants the request never names count too. Each variant without a test gets one `GAP: variant <name> of <path> has no test (<task or phase>)` line. The plan-reviewer agent file carries the same check in its own words.

## Contradiction check (every review kind)

`CONTRADICTION_CHECK` in the review brief asks the reviewer to compare each task's Done criteria with the request, the goal and `done_when` of its phase and the Done criteria of the other tasks. Two texts that cannot both be true get one `GAP: contradiction: <task> Done "<text>" against <request, phase or task> "<text>"` line. A report with such a line counts as `FAIL`, also when its verdict says `DONE`, so the planner fixes the plan before a dev sees it.

## Verdict format

The reviewer writes its report to the report path named in the prompt. A `VERDICT:` line ends the report (the parser takes the last one). It is one of:

    VERDICT: DONE
    VERDICT: FAIL
    VERDICT: BLOCKED

Gap lines use `GAP: <text>`. The cover review also writes `GAP-TASKS: <n>`.

The parser takes the last `VERDICT:` line. A missing or unknown verdict gives an empty verdict: no fix call, no exception, the run continues. A dispatch exception gives verdict `ERROR`, is logged, and the run continues.

## Settings

All limits are named settings in `agent-pipeline/tools/pipeline/configuration/limits.py`, exported from `configuration/__init__.py` next to `REVIEW_EXTRA_ROUNDS`.

- `PLAN_REVIEW_ROUNDS`: fix rounds per review point. Default 1.
- `PLAN_REVIEW_SMALL_MAX_TASKS`: largest task count for a one-phase feature that uses the light model. Default 7.
- `PLAN_EXTRA_TASKS_ALLOWED`: extra tasks allowed above `max_tasks` before cover review blocks. Default 10.
- `PLAN_REVIEW_MODEL_LIGHT`: model for phase, task, and small single review. Default Haiku.
- `PLAN_REVIEW_MODEL_HEAVY`: model for cover and big single review. Default Sonnet.

No literal model name or limit number lives in the review code. Change a setting in `limits.py` or through the pipeline configuration override.

## Agent

`agent-pipeline/agents/plan-reviewer.md` holds the reviewer prompt and the report format. It writes only the report file.
