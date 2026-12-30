---
paths: [agent-pipeline/]
summary: the pipeline's module map: the split tool modules and what each part of a planned stage does
---
# pipeline

## Plan forms
- `Graph: depends` (the current form): the header line `Graph: depends` in a stage's `TASKS.md`. Each task carries a `Depends:` list, and the driver runs the tasks in that dependency graph. Merge batches are keyed `b<k>`.
- Old form (group tokens): a `TASKS.md` without the header. The reader in `graph_legacy` takes it as is, its group tokens included. The file is never converted: no `Graph: depends` line is added to it.
- An older driver cannot read `b<k>` batch ids. Run a stage that has them only with a driver of this version.

## Split tool modules
- [cmd_guard_rules.py](../../agent-pipeline/tools/cmd_guard_rules.py) - sed and servectl rules of cmd_guard.
- [review_guard_rules.py](../../agent-pipeline/tools/review_guard_rules.py) - path, git and redirect rules of review_guard.
- [qrun_parts.py](../../agent-pipeline/tools/qrun_parts.py) - parsers of a finished test command's output.
- [agent_files_rules.py](../../agent-pipeline/tools/localmodel/agent_files_rules.py) - read-only tools of the explorer model.
- [localdev_pack.py](../../agent-pipeline/tools/localmodel/localdev_pack.py) - local developer context pack.
- [localdev_prompt.py](../../agent-pipeline/tools/localmodel/localdev_prompt.py) - local developer policy and system prompt.
- [plan_context_parts.py](../../agent-pipeline/tools/localmodel/plan_context_parts.py) - files the local model names per plan section.
- [audit_web_phases.py](../../agent-pipeline/tools/pipeline/audit_web_phases.py) - web and UI audit steps.
- [briefs_leads.py](../../agent-pipeline/tools/pipeline/briefs_leads.py) - code, doc and test slices of the briefs.
- [briefs_notes.py](../../agent-pipeline/tools/pipeline/briefs_notes.py) - note lines the briefs carry.
- [claude_proc.py](../../agent-pipeline/tools/pipeline/claude_proc.py) - headless `claude` processes and the signal guard.
- [cli_orch_cmds.py](../../agent-pipeline/tools/pipeline/cli_orch_cmds.py) - green check of `orch.py retry`.
- [cli_plan_batch.py](../../agent-pipeline/tools/pipeline/cli_plan_batch.py) - `plan.py batch` and dependency helpers.
- [plan_derive.py](../../agent-pipeline/tools/pipeline/plan_derive.py) - derived task fields of `cs-plan task`.
- [prompt_move.py](../../agent-pipeline/tools/pipeline/prompt_move.py) - moves batch prompt notes into their feature folder.
- [cli_wave_ask.py](../../agent-pipeline/tools/pipeline/cli_wave_ask.py) - BLOCKED ask text of the stage driver.
- [cli_wave_dry.py](../../agent-pipeline/tools/pipeline/cli_wave_dry.py) - `--dry-run` of the stage driver.
- [cli_wave_lock.py](../../agent-pipeline/tools/pipeline/cli_wave_lock.py) - lock files of the stage driver.
- [cli_wave_status.py](../../agent-pipeline/tools/pipeline/cli_wave_status.py) - status and follow views of the stage driver.
- [phases_publish.py](../../agent-pipeline/tools/pipeline/phases_publish.py) - publish steps after the release merge.
- [phases_test.py](../../agent-pipeline/tools/pipeline/phases_test.py) - final test and web-test batches.
- [plan_check_feature.py](../../agent-pipeline/tools/pipeline/plan_check_feature.py) - feature folder checks of `plan.py check`.
- [plan_check_notes.py](../../agent-pipeline/tools/pipeline/plan_check_notes.py) - carried-over and later notes checks.
- [plan_check_publish.py](../../agent-pipeline/tools/pipeline/plan_check_publish.py) - PUBLISH, UX and UI registry checks.
- [plan_check_stage.py](../../agent-pipeline/tools/pipeline/plan_check_stage.py) - one stage's TASKS.md checks.
- [plan_check_task_rules.py](../../agent-pipeline/tools/pipeline/plan_check_task_rules.py) - affected-pin warnings of a task.
- [plan_phases.py](../../agent-pipeline/tools/pipeline/plan_phases.py) - Plan.md phase rows and phase folders.
- [plan_rows.py](../../agent-pipeline/tools/pipeline/plan_rows.py) - refusal of a TASKS.md write that would drop a task row it cannot read.
- [plan_rules_done.py](../../agent-pipeline/tools/pipeline/plan_rules_done.py) - done-when, acceptance and release-flag rules.
- [plan_rules_gates.py](../../agent-pipeline/tools/pipeline/plan_rules_gates.py) - gate and path rules of plan_rules.
- [pr_checks.py](../../agent-pipeline/tools/pipeline/pr_checks.py) - CI, check-run and PR-alert gates before a stage PR merges.
- [pr_land.py](../../agent-pipeline/tools/pipeline/pr_land.py) - local merge, branch cleanup and dependabot sweep.
- [steps_dispatch.py](../../agent-pipeline/tools/pipeline/steps_dispatch.py) - dispatch helpers of the per-task state machine.
- [steps_gate.py](../../agent-pipeline/tools/pipeline/steps_gate.py) - escalation gate before the Sonnet dev.
- [steps_phase.py](../../agent-pipeline/tools/pipeline/steps_phase.py) - parallel phase steps and the web-tester flow.
- [vibe_brace.py](../../agent-pipeline/tools/pipeline/vibe_brace.py) - Vibe bash words the shell may expand unseen.
- [vibe_confine_rules.py](../../agent-pipeline/tools/pipeline/vibe_confine_rules.py) - recursive-grep rewrite of the Vibe bash hook.
- [worktree_marks.py](../../agent-pipeline/tools/pipeline/worktree_marks.py) - merged and review state of a job worktree.
- [worktree_refresh.py](../../agent-pipeline/tools/pipeline/worktree_refresh.py) - refresh of a job worktree onto its stage branch.
- [stale_base.py](../../agent-pipeline/tools/pipeline/stale_base.py) - a red check on a job branch behind the stage: rebase, then run the checks again.
- [rebase_fix.py](../../agent-pipeline/tools/pipeline/rebase_fix.py) - a retry rebase conflict goes to the merger before the dev; the lead is asked when it cannot resolve it.
- [worktree_setup.py](../../agent-pipeline/tools/pipeline/worktree_setup.py) - seed of a fresh job worktree.
- [retro_gate_lines.py](../../agent-pipeline/tools/retro/retro_gate_lines.py) - gate and review-round lines of the stage retro.
- [retro_waves.py](../../agent-pipeline/tools/retro/retro_waves.py) - batch and tool-use numbers of the stage retro.
- [ask_index.py](../../agent-pipeline/tools/search/ask_index.py) - index side of ask_code.
- [vibe_log.py](../../agent-pipeline/tools/pipeline/vibe_log.py) - call and refused-call logs of a Mistral Vibe session.
- [plan_report_claims.py](../../agent-pipeline/tools/pipeline/plan_report_claims.py) - report-prose and unverified-claim plan warnings.
- [pipeline_moved.py](../../agent-pipeline/tools/pipeline/pipeline_moved.py) - check of a gate's pipeline scripts that are not on disk.
