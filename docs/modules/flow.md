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
