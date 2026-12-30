# flow

One planned stage runs in this order: plan, batches, checks, review, merge. Each rule sits at the step it governs.

## 1. Plan
- A task is at most 8 predicted files (`TASK_FILES_FAIL`). A larger task fails `plan check` (`check_task_size`): split it by seam.
- The predicted file list is a guide for the dev, not a fence.
- Early plan (`early_plan` setting, off by default): when every task of a phase has merged, `early_plan_trigger.on_closing` starts the planning of the next phase beside the run, as `plan-early` (`cs-wave plan-early --feature F --phase P --commit C --dir D`). It starts nothing when the next phase has TASKS.md or a record already, has an unfinished dependency, or is the finish phase, and nothing when a check fails.
- State record: the trigger writes the JSON record named by `EARLY_PLAN_FILE` into the next phase's stage folder with status `planning` and the commit the plan is made from. The child sets `planned` or `failed` (`early_plan_state`). The record keeps a digest of the Plan.md row (goal, done_when, depends, paths).
- Recheck at phase start: `early_plan_recheck.recheck` settles the record before the phase starts (`cli_feature._run_phase`). It keeps the plan when the row digest matches, the status is `planned` and no task rests on a file changed since the recorded commit (a predicted path, the Pattern file, an input, a test file of its Test or Affected tests line), and the checks are green. It replans only the touched tasks in one session and keeps that result only when the checks are green. Otherwise it discards the plan, and the phase plans from scratch.
- Planning time: each phase plan writes one `phase-plan` line to the `metrics.jsonl` of the feature, with the seconds of each part that ran (`context_s`, `architect_s`, `checks_s`, `test_run_s`, `review_s`).
- Every failure falls back to planning at phase start: a `failed` record, an unreadable record, a dead planner, a planner wait past its limit, a replan that raises, red checks, a changed row or an unknown commit. No failure blocks a phase.
- The phase does not start while its record exists (`plan_start_gate`: the early plan is not accepted). The recheck removes the record on every path.

### Entries and their cards
- A feature made from backlog entries keeps them in `feedback/entries.md` of its folder (`entry_cards`). `cs-plan run` first probes each entry (`entry_probe`): one session runs the real code and its reply becomes `cards/<id>.md`: reproduction, scenarios, seams, the walk through the finish phase, decisions. A script marks each decision that was not run `[not checked]`. A probe that gives no card does not stop the plan: a line on stderr names the entry, and its reply is kept in the feature's scratch folder, so the next run does not pay again. A file with spec findings alone counts as no card.
- The entry line and its card go, unchanged, into the dev, reviewer, audit and fix-plan briefs. The examiner gets the card without its scenarios and without its path, so it writes its own.
- Plan checks for such a feature (`plan_entries`): `done-design:`, `entry-split:`, `entry-research:` (`practices/planning.md`).
- With `entry_session` on, a dev goes on in the finished session of the same entry (`entry_session.run_dev`), so an entry has one dev transcript. It starts fresh for another model, after a failed session, above `entry_session_max_context`, or when another dev is in that session.

## 2. Merge batches and slots
- Slot loop (`run_slots`): ask the next decision (`orch next`), start its dispatches in the step pool, wait for the first step to finish, record it, ask again. A finished step frees its slot at once. With no step running, a decision that is not a dispatch returns as it is.
- Order of choice: one model's starts run together (`order_by_model`), so its warm cache is reused.
- Caps: the pool size is the task cap (`MAX_PARALLEL_TASKS_DEFAULT`, 6). `--max-dispatches` caps Sonnet and Opus dispatches. `--max-waves` is an alias of it; the smaller value applies.
- Limits: a start that breaks a limit (`admit`) is refused with a `limit:` message. Nothing new starts, the running steps end, and the run stops with that message.
- Merge batches: a late batch has key `b<k>` and step id `merge-b<k>`. Close it with `merge_wave --close-batch b<k>`; `--close-wave N` closes an old-form step (graph_legacy).
- Haiku runs the dev first. Sonnet runs only after a Haiku failure. A plan gap, or a first run with no edit, goes to Sonnet at once with no second Haiku try (`straight_to_sonnet`).
- Old plans and logs: `graph_legacy` reads a plan's old-form TASKS.md and the merge dispatches of an old orch.jsonl. An older driver that reads a log with `b<k>` step ids is not supported.
- Restart: after a merge changes the pipeline tools, or an install sync changes them, the driver (it compares with the tools the process started with, so a change during planning counts) stops new starts, waits for the running steps, and re-execs (`request_reexec`, `reexec_now`). A re-exec never kills a running step. Driver state is on disk, so the new process resumes where the old one stopped. Dispatches that the deciding `next` logged and the driver did not start get a retry that does not count against `STALE_RERUN_MAX` (`release_unstarted`).

## 3. Checks
- A test that fails in the full run and passes when rerun alone is flaky (`FLAKY_LINE`). That holds for each runner whose output says where the failure lies: a file, a Go package, a Cargo target. A failure without a place, a run that ended early, a cut report and a rerun that held no test are never flaky.
- What a run says is read through one table of languages and runners (`agent-pipeline/tools/pipeline/configuration/languages.py`). A gate that is red on the base too is cleared only when every part of its output is known there: each failed test (with its suite and parameters), each early end of the run, and each other line that is not progress or the trace of a named failure. A new lint, type or coverage finding beside a known failed test keeps the gate red, and the report names it. A `NOT CHECKED` line says what a cleared run may hide.
- A failed test that passes alone clears a gate only when the output holds nothing else. Otherwise the whole gate must be green once more.
- A command that the pipeline built to run a changed test and that ran no test is no red of the task: the file is named as `NOT CHECKED`. So is a Go file behind a build constraint, Rust code behind a feature that is off, and a C++ program that the command does not build.
- A changed test file that no rule or runner covers is named in the step's report (`NOT CHECKED`, or left to the phase gate). It never counts as run.
- A run whose name filter matched no test is no pass: `cs-qrun` exits 3 and the test run is red.
- A script step whose own program breaks (its output ends in a Python traceback, or the file cannot be opened) is `BLOCKED` with the reason `SCRIPT_CRASH_REASON`: a pipeline fault. The driver asks the lead and starts no dev run. A script step that only gave no verdict runs again once, and the dev's result stays.
- A test or gate run that hits its time limit on an overloaded host (5-minute load above `OVERLOAD_LOAD_PER_CPU` per CPU) is waited out and rerun (`overload_wait`, `OVERLOAD_WAITS_S`: at most 30 min, then 1 hour; the wait ends when the 1-minute and 5-minute loads are low again, and the log says why and until when it waits). This covers driver script steps, the base preflight and `done_when`; no fixer run or retry session is used. A script step that still times out is BLOCKED.
- A script step waits while a file of the pipeline's own tools is unmerged (`merge_settle.py`, at most `MERGE_SETTLE_WAIT_S` after the merge began, one cap for all steps): a hand merge in that checkout breaks each script that imports it. A red run that the merge overlapped runs once more when the merge is over. A merge step does not wait.
- A green Test line part that took `TEST_LINE_WARN_SHARE` of `GATE_TIMEOUT_S` or more is named in the step's report, so it is split before the merged-tree run times out on it.

## 4. Review
- The reviewer reads the diff against the task's Done lines. Its verdict is `PASS`, `FAIL` or `ESCALATE`.
- The related-tests check (`review_checks.py`) ignores a failed test that is red on the job base too; a new failure in a file that was red already counts. For JavaScript, TypeScript, Go, Rust and C++ it also runs the tests that use the changed code (`agent-pipeline/tools/pipeline/lang_users.py`, by imports, at most `AFFECTED_RUN_MAX` files); changed code without such a test is named. A base run that cannot load a test, or that fails and names no test, proves nothing: the check reports that the tests could not run.
- An audit report that says `FIXES` and lists only nits is taken as `CLEAN` (`audit_intake.nits_only`), because the fix plan skips nits. A re-audit opens no new round for a nit.
- An audit answers each open nit with `fix` or a reason. A `fix` answer reaches the next fix plan, also when the audit ran again or escalated; the nit counts as planned only when the first fix plan reports `DONE`; when no fix plan follows, it goes to the backlog. Nits written after the last audit are filed into the backlog at the finish.

- The last phase of a feature made from backlog entries runs one examiner per entry (`audit-exam-<id>`, `examiner.py`), also when it has no audits. `examiner.judge` reads the findings of the status block: a finding blocks when it was reproduced, is new, is inside the entry and is high or medium. A block opens one fix round; the second look (`-2`) that still says `FIXES` goes to the lead, so the feature does not close. A report without the `unchecked` list, with a missing or unknown word in a finding, or that names a fault without a blocking finding, is no verdict: the step runs once more, then asks the lead. An entry whose every task was skipped and left no work (`entry_drops`), and a stage that landed, get no examiner. A scenario that cannot run on this machine is reported as not checked: the step ends `NOT-CHECKED`, the feature goes on, and the pull request, the end message and the lead get one line per scenario (`NOT CHECKED: <entry>: <text>`). `examiner_unchecked_blocks` asks the lead instead. A high or medium fault of the entry that was only read counts as such a scenario. Verdict `BLOCKED` stays a block: the examiner did not see the work. A second look gets the open scenarios of the first one and keeps each until it says that it ran (`unchecked_ran`). An entry of which nothing could be run stays in the backlog, blocked with the reason, when the backlog loop lands it (`examiner_unexamined_stays`). The probe and the examiner get the commands of the project's own settings and files (`project_commands`); no language is assumed. Files an examiner leaves in the checkout are named (`examiner_checkout`). The manual `eyes:` items stay with the acceptance reviewer.
- What an examiner proves wrong in the entry's card is added to that card (`Spec findings`), and the fix plan replans that entry only (`fix-scope:`, a start check). A fix task names its fault class and the other sites (`fix-class:`). Both checks read only the tasks the round added (`fix_round`), and the header check only a round whose brief asked for them. A plan that fails is written again before its tasks start.
- A finding outside the entries is filed to the backlog (`entry_leftovers`) and opens no fix round, except a critical or high one, or one without a severity word, of the audit that covers security (`off_entry_security_blocks`).

## 5. Merge
- A dirty checkout blocks the merge (`_local_merge_repo`). Nothing is deleted. The docs files that a docs-writer session leaves changed in the main checkout are committed when it ends (`docs_commit.py`), whatever its verdict. While a merge is open in that checkout they are not committed.
- Unreadable CI blocks the merge: a failed CI read raises `CiReadError` (`pr_checkruns`).
- Only the checked commit merges.
- CI drift fails the merge gate (checked only with `gates` configured): a CI run line no gate covers removes the merged job branches, as a red gate does. Controls: the `ci_drift_ignore` list and `"ci_drift": false` in `pipeline.json`.
- The PR check gates are in [pr-gates](pr-gates.md).

## Busy average (before)
- Measured 2026-12-27 with `busy_report` (`cs-wave metrics`) on stage backlog-auto-20261226-020024, phase 02-cleanup, its `orch.jsonl`.
- Method: busy average = sum over steps of (report `t` minus dispatch `t`) / (last report `t` minus first dispatch `t`). A dispatch with no report is not counted.
- Figures: 568 steps, wall 236.3 min, busy average 1.45.
- Difference: the longest single step is 16.9 min (not one step running 177.1 min as first recorded); the figure was not reproduced.

## Busy average (after)
- Measured 2026-12-27 on stage backlog-auto-20261227-043626, phase 02-plans, its `orch.jsonl` (main checkout stage folder, read only). Method as in the before section; the log shows overlapping steps (busy average above 1), so it is a new-driver run.
- After figures: live. 430 steps, wall 245.6 min, busy average 1.24.

## Busy average (replay)
- Measured 2026-12-27 with `schedule_replay` (`agent-pipeline/tools/tests/support/schedule_replay.py`, slots 6 = the default task cap) on the same recorded log: stage backlog-auto-20261226-020024, phase 02-cleanup, its `orch.jsonl`.
- Method: the real `run_slots` on a virtual clock with fake sessions. Only step id, task id and duration are copied from the log. A step waits for the previous step of its own task; the log holds no other edges, so the graph is an approximation and the figures are not the recorded run.
- Slot rule (a finished step frees its slot): 568 steps, wall 58.9 min, busy average 5.82.
- Round rule (start a set, wait for all): 568 steps, wall 191.5 min, busy average 1.79.
- Difference: the round rule replay (191.5 min) is not the recorded wall (236.3 min), and the slot rule runs more steps at once than the recorded run did (busy average 5.82 against 1.45 before). The missing merge batches and cross-task edges cause both; the replay figures are an upper bound on the gain, not a measurement of it.
