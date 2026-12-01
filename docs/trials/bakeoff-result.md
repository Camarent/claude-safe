# Large 4 validation report

Scope: model `mistral-large-4-0` only (owner decision 2026-12-01: Large 4 only, no real model call in this task).
Real model calls in this task: none. The numbers below are measured values from earlier runs, copied as they were measured. No number is invented; a cell marked "not measured" was not recorded.

## (a) Setup used

- Per-job config: `outside_workdir` deny, `include_project_context` false, `tools.bash` permission `always`.
- A `pre_tool` guard hook denies calls outside the job.
- `--add-dir` for the practices folder, read-only through the hook.
- Limits (steps, time, cost) come from settings.

## (b) Results

One row per run. Model: `mistral-large-4-0`.

| run | model | gate pass | tokens | cost | time | steps | denied | failed | files_read | cause |
|-----|-------|-----------|--------|------|------|-------|--------|--------|------------|-------|
| 1: pr-findings task-1 | mistral-large-4-0 | yes (tests pass) | not measured | about $0.163 | 196 s | 45 (step cap) | 20 of 50 shell calls | not measured | not measured | setup: vibe approval layer denied shell calls; step cap reached |
| 2: task not named in measured values | mistral-large-4-0 | yes (102 tests pass) | not measured | about $0.104 | 296 s | 33 | 10 shell calls | not measured | not measured | recursive grep denied; 0 lp calls; final report correct |

Run 2 task name is not recorded in the measured values.

## (c) Comparison

- Same task on Claude Haiku: two dev sessions, 33 turns, 66 s, about $0.022.
- Cost ratio: Large 4 costs about seven times Haiku on this easy task (about $0.163 against $0.022 for run 1).
- Price ratio: Large 4 costs about 31 percent of Sonnet 5.5 on the same tokens.

## (d) Setup fixes and their evidence

- Bash permission set to `always`: shell calls were denied by the approval layer (run 1: 20 of 50).
- `include_project_context` set to false: context was not needed for the task.
- Hook deny for calls outside the job: keeps reads inside the worktree.
- Read-only `--add-dir` for the practices folder: the model reads the rules, cannot write them.
- Stop rule added to the brief: the step cap was reached in run 1 (45 steps).
- `lp` named in the brief: run 2 made 0 lp calls before the fix.

## (e) Verdict

Large 4 is kept for dev tier 2, final-docs, plan review and fix-plan, and as the usage-limit fallback.
It costs about seven times Haiku on an easy task, so it is not used where Haiku works.

DROPPED: none
