---
paths: [agent-pipeline/]
summary: the pipeline's module map: the split tool modules and what each part of a planned stage does
---
# pipeline

## Purpose
The pipeline drives a planned stage. It checks the plan, dispatches one dev agent per task into a job worktree, reviews each result, merges the finished waves into the stage branch, runs the tests and audits, and opens the PR. Each part below keeps one job.
The top-level map of the repo is in [ARCHITECTURE.md](../ARCHITECTURE.md).

## Split tool modules
Each module below was split out of a larger one under `agent-pipeline/tools/`. The module it came from re-exports its names where its callers need them.
- [cmd_guard_rules.py](../../agent-pipeline/tools/cmd_guard_rules.py) - sed and servectl rules of cmd_guard.
- [review_guard_rules.py](../../agent-pipeline/tools/review_guard_rules.py) - path, git and redirect rules of review_guard.
- [qrun_parts.py](../../agent-pipeline/tools/qrun_parts.py) - summary and excerpt parsers of a finished test command's output.
- [agent_files_rules.py](../../agent-pipeline/tools/localmodel/agent_files_rules.py) - read-only tool implementations of the explorer model.
- [localdev_pack.py](../../agent-pipeline/tools/localmodel/localdev_pack.py) - local developer context pack for a planner or auditor.
- [localdev_prompt.py](../../agent-pipeline/tools/localmodel/localdev_prompt.py) - local developer policy file, task-header parsing, command allow-list and system prompt.
- [plan_context_parts.py](../../agent-pipeline/tools/localmodel/plan_context_parts.py) - files the local model names per plan request section, and their cache.
- [audit_web_phases.py](../../agent-pipeline/tools/pipeline/audit_web_phases.py) - web and UI audit steps and the UX block check.
- [briefs_leads.py](../../agent-pipeline/tools/pipeline/briefs_leads.py) - code, doc and test slices of the dev, fix and reviewer briefs.
- [briefs_notes.py](../../agent-pipeline/tools/pipeline/briefs_notes.py) - note lines the dev, fix and reviewer briefs carry.
- [claude_proc.py](../../agent-pipeline/tools/pipeline/claude_proc.py) - tracking of the headless `claude` processes and the signal guard.
- [cli_orch_cmds.py](../../agent-pipeline/tools/pipeline/cli_orch_cmds.py) - green-check of `orch.py retry` before any reset.
- [cli_plan_batch.py](../../agent-pipeline/tools/pipeline/cli_plan_batch.py) - `plan.py batch` and the `edit-task` dependency helpers.
- [cli_wave_ask.py](../../agent-pipeline/tools/pipeline/cli_wave_ask.py) - BLOCKED ask text of the wave driver.
- [cli_wave_dry.py](../../agent-pipeline/tools/pipeline/cli_wave_dry.py) - `--dry-run` of the wave driver in a scratch copy.
- [cli_wave_lock.py](../../agent-pipeline/tools/pipeline/cli_wave_lock.py) - lock files of the wave driver.
- [cli_wave_status.py](../../agent-pipeline/tools/pipeline/cli_wave_status.py) - status, metrics and follow views of the wave driver.
- [phases_publish.py](../../agent-pipeline/tools/pipeline/phases_publish.py) - publish steps after the release merge.
- [phases_test.py](../../agent-pipeline/tools/pipeline/phases_test.py) - final test, serve stop and web-test batches.
- [plan_check_feature.py](../../agent-pipeline/tools/pipeline/plan_check_feature.py) - feature folder checks of `plan.py check`.
- [plan_check_notes.py](../../agent-pipeline/tools/pipeline/plan_check_notes.py) - carried-over and later notes checks, and stage limits.
- [plan_check_publish.py](../../agent-pipeline/tools/pipeline/plan_check_publish.py) - PUBLISH, UX and UI registry checks.
- [plan_check_stage.py](../../agent-pipeline/tools/pipeline/plan_check_stage.py) - one stage's TASKS.md checks.
- [plan_check_task_rules.py](../../agent-pipeline/tools/pipeline/plan_check_task_rules.py) - affected-pin warnings of a task.
- [plan_phases.py](../../agent-pipeline/tools/pipeline/plan_phases.py) - Plan.md phase rows and phase folders.
- [plan_rules_done.py](../../agent-pipeline/tools/pipeline/plan_rules_done.py) - done-when, acceptance and release-flag rules.
- [plan_rules_gates.py](../../agent-pipeline/tools/pipeline/plan_rules_gates.py) - gate and path rules of plan_rules.
- [pr_checks.py](../../agent-pipeline/tools/pipeline/pr_checks.py) - CI, check-run and PR-alert gates before a stage PR merges.
- [pr_land.py](../../agent-pipeline/tools/pipeline/pr_land.py) - local merge, branch cleanup and dependabot sweep of a stage branch.
- [steps_dispatch.py](../../agent-pipeline/tools/pipeline/steps_dispatch.py) - dispatch helpers of the per-task state machine.
- [steps_gate.py](../../agent-pipeline/tools/pipeline/steps_gate.py) - escalation gate before the Sonnet dev.
- [steps_phase.py](../../agent-pipeline/tools/pipeline/steps_phase.py) - parallel phase steps and the web-tester flow.
- [vibe_confine_rules.py](../../agent-pipeline/tools/pipeline/vibe_confine_rules.py) - recursive-grep rewrite of the Vibe bash hook.
- [worktree_marks.py](../../agent-pipeline/tools/pipeline/worktree_marks.py) - merged and review state of a job worktree.
- [worktree_refresh.py](../../agent-pipeline/tools/pipeline/worktree_refresh.py) - refresh of a job worktree onto its stage branch.
- [worktree_setup.py](../../agent-pipeline/tools/pipeline/worktree_setup.py) - seed of a fresh job worktree.
- [retro_gate_lines.py](../../agent-pipeline/tools/retro/retro_gate_lines.py) - escalation, review-round, block and phase-size lines of the stage retro.
- [retro_waves.py](../../agent-pipeline/tools/retro/retro_waves.py) - wave and tool-use numbers of the stage retro.
- [ask_index.py](../../agent-pipeline/tools/search/ask_index.py) - index side of ask_code: ctags symbols, chunks and the embedding cache.

## Pipeline
- Plan checks: [plan_check.py](../../agent-pipeline/tools/pipeline/plan_check.py) (`check_stage`) runs the task-file checks. Each problem line starts with its kind token. [plan_problem.py](../../agent-pipeline/tools/pipeline/plan_problem.py) (`KIND_LEVELS`) sets the level: an `error` fails `cs-plan check`, a `warn` never does. The per-task checks are in [plan_check_task.py](../../agent-pipeline/tools/pipeline/plan_check_task.py).
- Model route: [e1.py](../../agent-pipeline/tools/pipeline/e1.py) (`model_for`) picks the model of every dev and reviewer dispatch. Each dispatch starts on Haiku. Sonnet runs only on an E1 event (`e1_event`): the dev gate stayed red after the Haiku tries, the dev reported ESCALATE, a reviewer reported ESCALATE, or a fix-gate dev ended BLOCKED or its re-merge FAILed. Why: the cheap model goes first, and the stronger one only where a named failure shows it is needed.
- Review outcome: [steps_review.py](../../agent-pipeline/tools/pipeline/steps_review.py) (`_after_reviewer`) decides what a reviewer report does next. A FAIL with a one-line exact fix (`is_exact_fix` in e1.py) gets one more review round. A plain FAIL goes to the lead. A FAIL whose only findings are nits becomes a PASS after the failed rounds (`is_nit_only_fail` in [verdicts.py](../../agent-pipeline/tools/pipeline/verdicts.py)).
- Worktrees: [worktree.py](../../agent-pipeline/tools/pipeline/worktree.py) creates the job worktrees and refreshes a job before it is rebased onto the stage. A retry on a moved stage rebuilds the job branch from the stage tip with `pick_commits`. The old branch tip is kept as a backup ref.
- Start: [graph_ready.py](../../agent-pipeline/tools/pipeline/graph_ready.py) (`graph_ready`) is the pure readiness selection: a task starts once its depends are merged and its Predicted paths are free; a wave merges once all its tasks passed.
- PR ready: [pr_ready.py](../../agent-pipeline/tools/pipeline/pr_ready.py) (`pr_ready`) is the pr-ready flow: the local gates and the CI wait run beside each other, and the PR is marked ready only after both are green.
- Plan checks: [plan_late_wave.py](../../agent-pipeline/tools/pipeline/plan_late_wave.py) (`plan_late_wave`) errors on a task placed in a later wave than its depends need; [plan_hub_chain.py](../../agent-pipeline/tools/pipeline/plan_hub_chain.py) (`plan_hub_chain`) warns on tasks chained only by one shared file.
- Affected tests check: `check_affected_entries` in [plan_entry_paths.py](../../agent-pipeline/tools/pipeline/plan_entry_paths.py) raises the `affected-entry:` error for an `Affected tests:` entry that is not one test file path (prose, a bare word or `conftest.py` fail). `none` and an empty entry pass. A path must exist in the repo or be a Predicted path of the stage. Without any `Affected tests:` line the rule has nothing to check, and no setting changes it.
- Test line shell operator check: `check_test_chain` in [plan_testcmd.py](../../agent-pipeline/tools/pipeline/plan_testcmd.py) errors on a bare shell operator in a `Test:` line (`||`, `|`, `;`, a leading `!`), since testrun runs each part without a shell. Wrap the line as `cs-qrun -- bash -c '...'`.
- Merge: [graph.py](../../agent-pipeline/tools/pipeline/graph.py) decides when each wave step runs. The steps are in [graph_merge_steps.py](../../agent-pipeline/tools/pipeline/graph_merge_steps.py). A merge that already sits in the stage is recognised in [graph_merge_fix.py](../../agent-pipeline/tools/pipeline/graph_merge_fix.py) and is not merged again. A repeat merge id closes its wave once its re-merge ends DONE.
- Release: the opt-in `release` section of `pipeline.json` bumps, tags and releases after the squash-merge. The rules are in [release.md](../release.md).
- Gates: [testrun.py](../../agent-pipeline/tools/testrun.py) runs each Test line inside one slot of the host-wide gate cap ([gate_slots.py](../../agent-pipeline/tools/pipeline/gate_slots.py), the `gate_slots` setting).
- Driver exit: the driver keeps running the other ready tasks. It exits 4 (`EXIT_BLOCKED`, [layout.py](../../agent-pipeline/tools/pipeline/configuration/layout.py)) only when nothing can run.
- Settings: named settings live in [literals.py](../../agent-pipeline/tools/pipeline/configuration/literals.py) and are read with `tool_setting`. Each has a default. A `tool_settings` entry in `pipeline.json` or an env override `CS_<NAME>` replaces it. `pipeline.json` is overlaid by `pipeline.local.json` in the workspace, and then by the `PIPELINE_OVERRIDES` env JSON. The `pipeline.configuration` facade resolves names lazily; a new topic file must be listed in its `_SUBMODULES`.
- Test selectors: [plan_ptest.py](../../agent-pipeline/tools/pipeline/plan_ptest.py) (`ptest_selector_problems`) checks that the test words of a `Test:` line match a test file, reading past wrapper words such as `cs-qrun --`.
- Task size: [planning.py](../../agent-pipeline/tools/pipeline/configuration/planning.py) (`TASK_FILES_FAIL`) fails `cs-plan check` above 8 predicted files, so a task splits by seam before it is dispatched.
- Test line checks: [plan_testcmd.py](../../agent-pipeline/tools/pipeline/plan_testcmd.py) (`check_test_comment`) rejects a `Test:` line that ends with a trailing ` #` comment, because the gate reads the comment as an argument. `check_gate_usage` checks the file paths a gate takes; the `path_flags` list of a `gate_usage` entry in `pipeline.json` names the flags a path may follow ([project.py](../../agent-pipeline/tools/pipeline/configuration/project.py)).
- UI e2e plan check: [plan_check_publish.py](../../agent-pipeline/tools/pipeline/plan_check_publish.py) calls `has_e2e_task` with `skip_fix=True`, so an audit-fix task never counts as the e2e task. The audit reads the same check in [audit_phases.py](../../agent-pipeline/tools/pipeline/audit_phases.py): once the post-publish `cleanup` step has run, the e2e finding is not re-checked, because cleanup has deleted the task files it reads.
- Plan check kinds added in the plan-checks stage. None of them reads a setting, so a repo without any setting gets the same rule, and a repo whose files never match the rule sees no line:
  - `wave-chain:` (error, [plan_wave_chain.py](../../agent-pipeline/tools/pipeline/plan_wave_chain.py), `wave_chain_problems`): two tasks in different waves share a Predicted path and the later one has no depends chain to the earlier. Repos with no shared path across waves see nothing.
  - `orphan-task:` (error, same module, `orphan_problems`): a `task-N.md` file in the stage folder that TASKS.md does not list, usually a dropped replan. A folder with no extra task file sees nothing.
  - `ui-flag:` (error, [plan_check_publish.py](../../agent-pipeline/tools/pipeline/plan_check_publish.py), `ui_flag_problems`): a task whose `UI:` line disagrees with its Predicted paths or its title. The paths are judged by `is_ui_path` with the `ui_paths` setting, which falls back to the `UI_PATHS` default when unset. A stage with the `ui` flag and no UI task gets one error that tells the planner to drop the flag. The per-task check runs for every stage, with or without the flag.
  - `affected-entry:` (error): see the Affected tests check above.
  - `report-path:` (error, [plan_entry_paths.py](../../agent-pipeline/tools/pipeline/plan_entry_paths.py), `report_path_problems`): a `Type: report` task whose Outputs path lies under the work folder or is git-ignored, while its Test line names it by a relative path. The message gives the absolute path to use. A tracked relative output passes. A repo with no report task sees nothing.
  - `stress:` (error, [plan_no_stress.py](../../agent-pipeline/tools/pipeline/plan_no_stress.py), `stress_problems`): a Done line that asks for a run under artificial CPU stress (`STRESS_DONE_RE` phrases). A forbidding word among the `STRESS_NEG_WORDS` words before the phrase exempts it, so `no busy loops` passes. The phrase list is a constant of configuration/planning.py.
  - `test-config:` (error, [plan_testroot.py](../../agent-pipeline/tools/pipeline/plan_testroot.py), `check_front_config`): a front-end Test: part (vitest, jest, run directly, through npx or a package script) runs from the repo root, where no config of that runner exists, while a folder above its test file holds one. The error names that folder and the two fixes. A part after `cd` is not checked, and a part that passes a config flag such as `--config` is exempt. A repo with no front-end Test line sees nothing.
- E2E start gate: `start_block_lines` in [plan_start_gate.py](../../agent-pipeline/tools/pipeline/plan_start_gate.py) runs the `ui_e2e_problems` rule (kind `e2e`, the `START_BLOCKING_KINDS` set) when `cs-wave run` starts a stage. A stage that fails it does not start, and the output gives the Done wording the task needs (`START_DONE_WORDING`). The rule reads TASKS.md and the task files only, with no git command. It applies only to a stage with the `ui` flag, so a stage without that flag starts as before.
- Testrun operator refusal: testrun.py (`_bare_note`, `_bare_refusals`, `_run_lead`) never runs a Test line with a bare shell operator (`bare_part`: `||`, `|`, `;`, `&`, `<`, `>`, or a leading `!`). It records a FAIL note that names the fix, `cs-qrun -- bash -c '...'`. The plan check `check_test_chain` in [plan_testcmd.py](../../agent-pipeline/tools/pipeline/plan_testcmd.py) flags the same line before dev starts. No setting is read: a Test line of plain commands is unaffected.
- Source guard tests: `guard_cmd` in [gate_source_guards.py](../../agent-pipeline/tools/pipeline/gate_source_guards.py) runs the `source_guard_tests` files that exist, through `affected_test_cmd` with `{files}` filled in. It runs only when the job diff changes a test file. The task gate calls it through `_guard_red` in testrun.py. The default of `source_guard_tests` is an empty list, and the default of `affected_test_cmd` is unset, so a repo without either setting runs no source guard.
- Path gate own id: `_is_flagged` in [gate_paths.py](../../agent-pipeline/tools/pipeline/gate_paths.py) flags a `task-N` in an assert only when it is the job's own id on a job branch (`_job_task_id`, a retry suffix dropped), or the `/job/` text. Off a job branch every task id counts, except a fixture step id. No setting is read.
- Busy loop command guard: `busy_loop_why` in [cmd_guard_rules.py](../../agent-pipeline/tools/cmd_guard_rules.py) denies a shell loop whose body holds only the `BUSY_LOOP_NOOP` words (`:`, `true`, `continue`), unless the loop head runs a `BUSY_LOOP_WAIT` word (`sleep`, `read`, `wait`). Comments are ignored. `cmd_guard` runs it on each Bash command it checks, with no setting.
- BLOCKED retry hint: [cli_wave_ask.py](../../agent-pipeline/tools/pipeline/cli_wave_ask.py) (`_ask_text`, `_retry_role`) prints the `orch.py retry --step` command. An agent step's retry adds `--note` (`RETRY_NOTE_FLAG` in [verdicts.py](../../agent-pipeline/tools/pipeline/configuration/verdicts.py)); a merge or script step takes no note.
