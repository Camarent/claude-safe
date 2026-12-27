# flow

One planned stage runs in this order: plan, waves, checks, review, merge. Each rule sits at the step it governs.

## 1. Plan
- A task is at most 8 predicted files (`TASK_FILES_FAIL`). A larger task fails `plan check` (`check_task_size`): split it by seam.
- The predicted file list is a guide for the dev, not a fence.

## 2. Waves
- Haiku runs the dev first. Sonnet runs only after a Haiku failure. A plan gap, or a first run with no edit, goes to Sonnet at once with no second Haiku try (`straight_to_sonnet`).

## 3. Checks
- A test that fails in the full run and passes when rerun alone is flaky (`FLAKY_LINE`).

## 4. Review
- The reviewer reads the diff against the task's Done lines. Its verdict is `PASS`, `FAIL` or `ESCALATE`.

## 5. Merge
- A dirty checkout blocks the merge (`local_merge_repo`). Nothing is deleted.
- Unreadable CI blocks the merge: a failed CI read raises `CiReadError` (`pr_checkruns`).
- Only the checked commit merges.
- The PR check gates are in [pr-gates](pr-gates.md).

## Busy average (before)
- Measured 2026-12-27 with `busy_report` (`cs-wave metrics`) on stage backlog-auto-20261226-020024, phase 02-cleanup, its `orch.jsonl`.
- Method: busy average = sum over steps of (report `t` minus dispatch `t`) / (last report `t` minus first dispatch `t`). A dispatch with no report is not counted.
- Figures: 568 steps, wall 236.3 min, busy average 1.45.
- Difference: the longest single step is 16.9 min (not one step running 177.1 min as first recorded); the figure was not reproduced.

## Busy average (replay)
- Measured 2026-12-27 with `schedule_replay` (`tests/support/schedule_replay.py`, slots 6 = the default task cap) on the same recorded log: stage backlog-auto-20261226-020024, phase 02-cleanup, its `orch.jsonl`.
- Method: the real `run_slots` on a virtual clock with fake sessions. Only step id, task id and duration are copied from the log. A step waits for the previous step of its own task; the log holds no other edges, so the graph is an approximation and the figures are not the recorded run.
- Slot rule (a finished step frees its slot): 568 steps, wall 58.9 min, busy average 5.82.
- Round rule (start a set, wait for all): 568 steps, wall 191.5 min, busy average 1.79.
- Difference: the round rule replay (191.5 min) is not the recorded wall (236.3 min), and the slot rule runs more steps at once than the recorded run did (busy average 5.82 against 1.45 before). The missing merge batches and cross-task edges cause both; the replay figures are an upper bound on the gain, not a measurement of it.
