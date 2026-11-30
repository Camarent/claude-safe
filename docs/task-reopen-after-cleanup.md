# task-14 reopen after cleanup (stage retro-m25-followup2, a306-a308)

Evidence: `.work/retro-m25-followup2/orch.jsonl` (read-only). Code cites are symbol-first; line numbers are from this tree.

## (a) What made a307 and a308 appear
- task-14 timeline (orch.jsonl): a275 scout (`research task (Type: research)`) BLOCKED, then a retry; a276 scout DONE; a277 research apply committed `docs/cost-lp-nav.md`; a278 Test run DONE; a279 merge-w4 merged task-14; a306 cleanup (script, "deleted 314 files"); a307 quality run for task-14; a308 reviewer for task-14.
- Research routing: `steps.py` `_next_step` (line ~818) sends a task to `_next_research` when `is_research` is true. `_next_research` (`steps.py:800`) returns `None` (task passed) when the last event is a Test run with verdict DONE.
- `is_research` (`steps.py:760`) calls `task_type(read_text(<stage>/task-14.md))`. `read_text` (`util.py:189`) returns "" for a missing file. `task_type` (`plan_files.py:413`) returns `code` when no `Type:` line is found.
- Cleanup `_cleanup_step` (`phases.py:343`, prompt line 354) deletes `task-*.md`. After a306 `task-14.md` is gone. Checked: the file no longer exists in `.work/retro-m25-followup2/`; `TASKS.md` is kept.
- So `is_research` is false after a306. `next_step` (`steps.py:602`) takes the code path: script DONE -> quality run a307 -> reviewer a308. The branch from the Test-run event to the quality run is inferred from the dispatch sequence; not every branch was traced (unverified).

## (b) Why the reviewer found no job worktree
- Reviewer a308 result: "review not started: task task-14 has no job worktree to review". The reviewer raises it in `worktree_merge.py` `review_begin` (line ~563, read from an earlier note, not re-checked here). The driver logs it as FAIL ("verdict BLOCKED not valid for reviewer").
- Why no worktree: task-14 was already merged at a279 (merge-w4). The job worktree goes with the merge (`graph.py` comment near line 541 says "the merge script removes it"; unverified, the removal code was not read).
- Root cause: a research task has no job worktree by design (scout writes the report; `research_apply.py` commits to the stage branch). The code path sends a merged research task to a reviewer that needs a worktree.

## (c) Does the driver re-decide from deleted task files?
- Yes. `decide` (in `graph.py`) re-runs after cleanup. The task list comes from `TASKS.md` (kept). Per-task type comes from the task file through `is_research`, `is_webtest` and `is_report` (`steps.py`, `is_webtest`/`is_report` near line 123). With the file gone these fall back to `code`.

## Steps needing stage branch
- merge-w4-late (a312): BLOCKED. "pathspec 'stage/retro-m25-followup2' did not match any file(s) known to git". Cause: branch-cleanup (a304) deleted `stage/retro-m25-followup2` after master-merged (a303) squash-merged the PR. Verified from the log line only.
- Late-merge step names (from `graph.py` `_late_merge`, which builds its merge steps with `graph_merge_steps.py`, and `cli_wave.py:598`): `merge-w<N>-late`, `merge-w<N>-late<k>`, `merge-w<N>-p<k>`, `merge-fix-w<N>`. Any of these dispatched after branch-cleanup needs the stage branch and fails the same way. Which of them run after the final steps is not verified beyond a312.
- Other final steps (a293-a305, a302 pr-ready, a303 master-merged, a304 branch-cleanup, a305 index-refresh, a306 cleanup): no record in the log shows them needing the stage branch. Not verified beyond the log.

## Settled-task wait (driver-gates task-7)
- `decide` now calls `_unsettled_action` before `_closing_phases`: the final steps wait while a task has an open step, for example a retry after its wave merged. This does not fix the lost `Type:` after cleanup.

Unverified: merge removes the job worktree (removal code not read); `is_finish_phase` (`graph.py`, near line 725) not traced; the exact branch from a278 to the quality run not traced.

## Fix
- Applied (task-25). The Type now lives in the TASKS.md row, so cleanup (which keeps `TASKS.md`) does not lose it:
  - Writer: `plan_files.py` `bullet` writes ` - type: <Type>` into the row when the entry has a Type; `cli_plan.py` `_add_task` and `plan_insert.py` `_plan` put the `--type` value on the new entry. Rows without a Type are written as before.
  - Reader: `plan_files.py` `BULLET` (optional `type` group) and `tasks.py` `_task_row` (bullet branch) read it; `parse_tasks` returns it as `type`.
  - Predicates: one helper, `plan_files.py` `task_type_of(d, stage, tid)`, reads the task file's `Type:` while the file exists, else the row's `type`, else `code`. `steps.py` `_task_type` and `testrun.py` `_webtest` call it; `is_research`, `is_webtest` and `is_report` use it.
  - Tests: `test_graph_reopen_after_cleanup.py` (expectedFailure removed; webtest/report/research/no-Type cases added, with and without the task file), `test_task_line_format.py` (writer and reader round trip).
  - Cite by symbol, not line: the row regex is `plan_files.py` `ROW_TYPE`, read by `BULLET` and by `tasks.py` `_task_row`; `read_entries` gives the rows that `task_type_of` falls back to.
- Rows written before this change carry no Type: a cleaned stage with such rows still falls back to `code` (unchanged behaviour, not fixed for old stages).
- Rejected: "expected behaviour". A reviewer must not run for a merged research task; this is a defect.
