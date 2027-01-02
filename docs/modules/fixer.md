---
paths: [agent-pipeline/tools/pipeline/fixer_hook.py, agent-pipeline/tools/pipeline/fixer_report.py, agent-pipeline/tools/pipeline/fixer_metrics.py, agent-pipeline/tools/pipeline/ask_cause.py, agent-pipeline/tools/pipeline/last_resort.py, agent-pipeline/tools/pipeline/dev_rung.py, agent-pipeline/tools/pipeline/configuration/ask_causes.py, agent-pipeline/agents/fixer.md]
summary: auto-fixer pause hook: when the driver exits blocked on a pipeline fault, or on project code after every escalation failed, one fixer session runs, then the driver relaunches; who handles each block
---
# auto-fixer

## Purpose
A stage step can block the driver on a cause the driver cannot pass alone. The driver then writes the block to disk, exits blocked and waits for the lead. The auto-fixer clears that pause without the lead when the cause is a fault of the pipeline: a wrong plan file, a broken state, a tool or the environment. It is also the last resort for project code, after every other escalation ran and failed. On a healthy run it costs nothing. After a blocked exit with such asks, it runs one fixer session per pause, the session writes one fix report per ask, and the driver is relaunched. The lead gets the asks back only when the fixer cannot fix them, or when a fixed ask blocks again.

A red check of a task goes up the whole dev ladder first (see [flow.md](flow.md) and [rework.md](rework.md)). `cs-numbers` shows the fixer sessions by the `cause` of their reports (`code`, `pipeline`, other, no report): a `code` session did the work of a dev.

## Pause hook (trigger and loop)
- `launch` (`pipeline/fixer_launch.py`) starts the hook for every run in every repo. `wave.py` calls it before `cli_wave.main` for `cs-wave run` and `cs-wave feature` (the `WAVE_MODES`). It runs the driver as a child process with the `ENV_FIXER_CHILD` marker and forwards SIGTERM, SIGINT and SIGHUP to that child. It returns None, and the driver runs in process, for a dry run, a call with no stage name, a child that already has the marker, `--no-fixer`, or the `fixer` setting off. The launcher `scripts/pipeline_auto.py` only sets the permission flags and execs `cs-wave`; it does not start the fixer.
- `supervise` (`pipeline/fixer_hook.py`) runs the driver through `run_driver`. It runs the fixer only when the driver exits with `EXIT_BLOCKED` and `FixerSettings.enabled` is true. The driver and the fixer never run at the same time: `supervise` is sequential.
- Open asks come from `read_open_asks`. It parses the stage's BLOCKED.md with `open_asks` (`pipeline/cli_wave_ask.py`) and keeps the step of each ask whose step the stage knows (the TASKS.md task ids and the steps named in orch.jsonl), each step once, in order. An ask with no known step is dropped; when none is left, it gives `FIXER_FALLBACK_ASK`, so the fixer still runs once. No BLOCKED.md, or a blank one, means no open ask and the blocked code is returned as before.
- `run_fixer` starts one fixer session for the open asks it may take (see Who handles a block). Its prompt is `FIXER_PROMPT`; each ask gets a report path from `report_path`.
- After the session, `_run_status` reads the headers of the reports and sets one run status. `record` writes the metrics event (see below). Then `supervise` relaunches the driver.
- Loop stops, and the blocked code goes to the lead, when:
  - no open ask may start a session (see Who handles a block);
  - an ask returns after a fixer run (`fixed` set): the fix did not clear it;
  - the run status is `needs-lead`, `needs-owner` or `failed`. After a last resort on the last look of an entry the driver runs once more: that entry lands as not met;
  - an ask has used `max_runs` fixer runs (counted per ask id in `runs`).
- A run with no valid report for one ask has status `failed` (`FIX_RUN_FAILED`); it is not a header word.

## Who handles a block
`ask_cause` ([ask_cause.py](../../agent-pipeline/tools/pipeline/ask_cause.py)) reads the class of each open ask from the stage log: the newest report since the last retry of its step, with its role, verdict, dispatch cause and marks. `last_resort` ([last_resort.py](../../agent-pipeline/tools/pipeline/last_resort.py)) says what follows, in this order:
- A plan far over `max_tasks` (the block holds the words of `LIMIT_ASK`): the lead, never the fixer. Nothing is broken, and a new start of the run runs the plan.
- A decision: the lead, never the fixer.
- The fixer already had its session as the last resort: the lead, whatever the work ended in after it. This counts per task, entry, merge batch or check, over all steps that ask about it. Only a reset by the lead allows another one.
- A fault of the pipeline, or an ask nothing is known about: the fixer, at once (`pipeline_fault`). Two claims are held against the files first. A piece that an output calls missing is the project's code when a folder of the repo or of a Predicted path has its name, or a file of a kind the task changes. A `PLAN GAP` that only a dev names is no fault of the plan when the architect round on it left the task file as it was.
- A red test run that no dev can turn green (`classify_test_run` in `STOP`, or a `Test:` line that selects no test): the lead. No rung is sent for it.
- The project's code: the fixer is the last resort. Every escalation that exists for that kind of block must have been dispatched and have taken a turn since the lead's last reset of the step. Then the fixer gets one session (`last_resort`); its prompt lists what each rung tried and its result. For a red Test line or task gate that is the text of `red-stop-<task>.md`, which the stop wrote: what failed, where it began and what each dev run reported. Known secrets are masked. When that fails too, the lead is asked.
- A rung that is missing or empty: no fixer. The driver sends a task back to that rung once by itself (`dev_rung`), not when the automatic retry of an empty run repeated it already; for the other kinds, and when the rung stays empty, the lead is asked and the line names the rung. A model below one that ran is never sent.

A session ran ([rungs.py](../../agent-pipeline/tools/pipeline/rungs.py), the one definition) when the metrics hold its dispatch with turns, or when its report holds a verdict of its own. A report that is missing, a stub, without a verdict or marked as `NOT RUN` counts as none. A rung took a turn (`took_turn`) when such a session ran on it. The failed run of a second provider does not stand for the rung, as its step runs again on claude; the stop only names it. A dev ladder starts over after a reset by the lead or the fixer. One session takes asks of one case; the faults of the pipeline go first. An entry waits for the last resort only while the hook has a run left for it (`max_runs`). The words are in `configuration/ask_causes.py`.

| Cause of the block | Escalations that must run first | Who handles it after them |
|---|---|---|
| `test_run`, `task_gates`, `quality_run`, `related_tests`, `verify`: red | the dev ladder from the first model used: Haiku, Sonnet | fixer once, then lead |
| reviewer `FAIL` or `ESCALATE` after the last round | the same dev ladder (the extra review round is its Sonnet run) | fixer once, then lead |
| auditor `FIXES` after the last fix round | each fix round before that look, with a dev on each of its tasks for that audit | fixer once, then lead |
| examiner `FIXES`, proved | `fix-plan-1`, then `fix-plan-exam` with a task for each open finding ([examiner](examiner.md)) | fixer once; then the entry lands as not met, or the lead when its code cannot be told apart |
| examiner `FIXES` without a proof | `fix-plan-1`; an extra round does not exist for it, so the fixer never gets it | lead |
| `final-test` `FAIL` | `fix-plan-test` | fixer once, then lead |
| `final-webtest` `FAIL` | `fix-plan-web` | fixer once, then lead |
| `test-lines` `FAIL` (it runs no proof script of an examiner: [examiner](examiner.md)) | `fix-plan-test-lines` | fixer once, then lead |
| `pr-ready`: red CI, red gates, open alerts | each `fix-plan-pr-<k>` that was sent, at least one | fixer once, then lead |
| `merge-b<k>`, `fix-gate-b<k>` with red gates | the gate fix on Haiku and on Sonnet | fixer once, then lead |
| `merge-b<k>`, `merge-fix-b<k>`, `merge-fix-<task>` (the rebase of a retried task) with a conflict | the merger of the conflict | fixer once, then lead |
| `acceptance` `FAIL` | none exists | fixer once, then lead |
| a red check of any other step | none is known | lead |
| a red test run that no dev can turn green: no test selected, or a result that is not known | none | lead |
| `SPEC-CONFLICT`, `NO FIX` | none: a decision | lead, or the owner |
| `PLAN-ERROR`, `PLAN GAP` after the plan rounds | none: a wrong task file | fixer |
| `PLAN GAP` of a dev, and the architect changed nothing in the task file | the dev ladder: Haiku, Sonnet | fixer once, then lead |
| a red check that misses a module or file of the project itself, still so after the environment repair | the dev ladder: Haiku, Sonnet | fixer once, then lead |
| a red check that misses any other tool or module, still so after `env_repair_test` or `env_repair_gates` | none: a tool or the environment | fixer |
| `escalation_gate`, `preflight`, `scope`, `docfix`, `plan_fix_check`, `research_apply`, `empty_diff` | none: a step of the pipeline did not do its work | fixer |
| `other`, or a newest dispatch without a report, whatever an older report says | none: a broken state | fixer |
| reason codes `no_verdict`, `no_report`, `stub`, `check_error` and the like | none: the code was not judged | fixer |
| a script step `BLOCKED` or crashed, without a red check in its report | none: the script, the host, the login or the state | fixer |
| a start check, a wrong task list, tasks that cannot start, unmerged done tasks | none: the plan or the state | fixer |
| `e1a` to `e1d`, `route` | as the report of that session says: they name a model choice, no fault | as that report says |
| dev `BLOCKED` or `ESCALATE` without a mark | as the report it answers says; without one the dev ladder: it is project code | as that report says, else fixer once, then lead |
| a manual step, the merge pause | none | owner or lead |

The retro groups blocks by other words (`retro/block_causes.py`: cite, gate, ignored path, tooling, other). They are labels of its digest and route nothing.

## Switches
- `--no-fixer` (`NO_FIXER_FLAG`) is an option of `cs-wave run` and `cs-wave feature`. `scripts/pipeline_auto.py` passes it through unchanged. `launch` reads it and does not start the hook.
- Project key `fixer` (`FIXER_KEY`, in `PROJECT_DEFAULTS` of `pipeline/configuration/defaults.py`), with two settings:
  - `enabled` (`FIXER_ENABLED_KEY`, default on): `false` makes the driver exit blocked as before and no fixer runs.
  - `max_runs` (`FIXER_MAX_RUNS_KEY`): fixer sessions per open ask before the lead is asked.
- `fixer_settings` reads the project key; the `--no-fixer` option wins over it.

## Fixer agent
`agent-pipeline/agents/fixer.md` (`fixer`, sonnet, tools Read, Write, Edit, Bash, Glob, Grep). One session per pause: it reads the block, fixes the cause, writes one fix report per ask, files a task for a root cause it leaves open, then the driver is relaunched. It escalates to the lead only for a redesign.
- In-place repair: the fixer repairs the cause where it sits (the job worktree for code, the stage files for a plan cause) and does not rebuild the task. It runs the proof command and writes `fixed` only when that command ran and passed.
- Plan causes: a wrong phase done_when is fixed with `cs-plan amend --done-when`, and the fixer runs the proof command on the new check. A replan goes through `cs-plan replan` with the lesson as its note: the plan files move into a backup folder ([plan_backup.py](../../agent-pipeline/tools/pipeline/plan_backup.py)) and the phase plans again.
- Project code: the fixer edits it only when its prompt says LAST RESORT. Otherwise it gives the cause back: status `needs-lead`, with the file and the fault.
- A fix in a job worktree is followed by `orch retry`. That retry is refused while the job worktree holds uncommitted tracked edits, unless `--discard` is given, which drops them. Uncommitted edits left by a fix are therefore lost on that flag, or block the retry without it.
- Missing retry: when a fixed ask has no `orch retry` event for its step, the fixer hook writes one ([fixer_retry.py](../../agent-pipeline/tools/pipeline/fixer_retry.py), through `orch retry` with a note marked as the hook's). That retry does not reset the run cap: the fixer runs of the ask still count toward `max_runs`.

## Fix report
- Path: `<stage>/fixes/fix-<ask-id>.md`. The folder is `FIXES_DIR` (`fixes`); the file name is `FIX_REPORT_NAME`. One file per ask.
- Written with `cs-report write --report PATH` ([report_write.py](../../agent-pipeline/tools/pipeline/report_write.py)): from the input file `PATH.in`, which the fixer writes with the Write tool: the fields as one JSON object, then the body. An unknown, missing or wrong field is refused in the same session and nothing is written.
- Header, first in the file: the fields of `FixHeader` (`ask_id`, `step`, `cause`, `status`, `proof`), read by `parse_header`. Their words are fixed:
  - `cause`: one of `FIX_CAUSES` (`plan`, `code`, `pipeline`, `environment`, `flaky`, `reviewer`, `other`).
  - `status`: one of `FIX_STATUSES` (`fixed`, `partial`, `needs-lead`, `needs-owner`). `needs-lead`: the lead session can clear it (a tool, the environment, a replan). `needs-owner`: only the owner can answer. `proof` is the command that shows the fix.
- Files line: an optional line right after the five header fields, `files:`, holds the repo-relative paths the fix changed. `report_files` reads it.
- Decision line: an optional line after those, `decision:`, read by `report_decision`. A `needs-owner` report must have it: it is the question to the owner. In any other report it is a choice the fixer made itself; it stays in the report and nobody gets a message.
- Root cause line: `root cause:`, read by `report_root_cause`. It says what became of the root cause: `fixed`, `task <id> in the project`, `task <id> in the pipeline project` or `no task: <reason>`. `cs-report write` refuses a report without it, `fixed` under any status but `fixed`, and a task id that is in no backlog. When the hook turns a fixed run into partial, `note_partial` replaces `fixed` on this line.
- Body: the block, how the cause was found, every changed file with its reason, the verification run and its result, what is left open.

## Committed fixes
A pipeline-cause or code-cause fix edits files. Before this rule, those edits could stay uncommitted in the main checkout. The MAIN-DIRT clear then dropped them, so the retry ran on the old code while the report said fixed. The agent now commits every changed file through `wt.py commit` on the stage branch before `orch retry`, and names the files in the files line. The `wt commit` step stages all changes first, so a mode-only change (a file mode that differs from the index, content unchanged) is committed too.
- The driver check: after a run, `uncommitted` finds each file of the files line that still has a git status entry. A report marked fixed with such a file is set to partial, and `uncommitted_note` adds those files to the report.
- Red merge: a fixer repair of a red merge of a task group is closed with `merge_wave.py --close-batch b<k> --subject "fix(<area>): <what>" --files <paths>`, not by a retry. It commits only the `--files` paths with the subject, runs the merge gates and the merged-test lines, then records the merge step `merge-b<k>` DONE. The job branches may already be gone, so the driver resumes from that DONE record.
- A fix-gate ask of merge step `merge-b<k>` (`fix-gate-b<k>`) counts as closed when that step's `merge-b<k>` report is DONE. The fixer hook then writes no retry for that merge step.
- `--close-batch` is BLOCKED, and records nothing, when a task of the merge is not merged, no `merge-b<k>` ladder report exists, the main checkout is off the work branch, uncommitted changes lie outside `--files`, the `--subject` is not `<type>(<area>): <what>`, or a git commit fails. A red gate stops it too, and then the merge stays open.

## Root cause
A cleared block is not a fixed cause, so every text that names a fixer's root cause says one of the forms of the root cause line.
- The fixer files the task itself, with the command every agent uses: `cs-backlog seen` for a cause with an open entry, else `cs-backlog add`; `--pipeline` for a fault of the pipeline ([backlog](backlog.md), C1).
- The readers are the blocked message and the give-up message of the loop (`root_causes` in `fixer_hook.py`) and the feature retro, which lists every fix report (`root_cause_lines` in `feature_retro.py`; `not recorded` for a report from before the line existed).

## Who hears of a block
`blocked_notifier` ([blocked_notice.py](../../agent-pipeline/tools/pipeline/blocked_notice.py)) is called once at each final block of a run the owner started.
- A question goes to the owner at once, with its text. `owner_question` takes it from each `needs-owner` report and from the block lines the driver marks as waiting for a person: a manual step, a manual check of a phase, and `NO FIX`.
- A block about the code or a decision says so, with the line of its ask. Any other block, also one with a missing or failed report, is tooling or environment. The terminal says so for the lead session. The owner's message goes out at once too, but without a sound, and says that no decision is needed yet.
- No message is held back for another job to send later: such a job can be off, busy or killed, and the block would reach nobody. The stuck reminder is a second call, with a sound, in a project the loop timer watches ([backlog](backlog.md), C17).
- A run that blocks again is told again, also with the same text. A message that cannot be sent is shown in the terminal.
- A mistyped report does not hide a question (`report_question`): a `decision:` line counts under any status but `fixed` and `partial`.

## Metrics
Each fixer run writes one `fixer_run` row (`EV_FIXER_RUN`) to the stage's metrics log through `record_run` in `pipeline/fixer_metrics.py`. The row holds the stage, the ask ids, start and end, the run status (`fixed`, `partial`, `needs-lead`, `needs-owner` or `failed`), and tokens and cost when the session reports them. `case` says why it ran (`pipeline_fault` or `last_resort`, the latter with the `rungs` per ask). `model` is the model that answered, else the one of the agent file; `effort` is that of the agent file, as no flag sets either. `summary_line` prints the counts for the feature retro, so the retro shows how many blocks the fixer cleared and how many came back to the lead.
The session that reads the numbers of a finished batch is no fixer: its row is `retro_run` (`EV_RETRO_RUN`). Older logs hold it as a `fixer_run` without a digest. Both count in the cost of the batch.

## Tests
`agent-pipeline/tools/tests/test_fixer_hook.py` (stub driver and fixer: one pause with open asks starts one fixer run and relaunches the driver; the same ask returning stops the loop; a run with no report counts as failed). `test_fixer_launch.py` covers the child run of `launch`. `test_pipeline_auto_fixer.py` covers `--no-fixer`, and `test_fixer_config.py` the `fixer` project key. `test_fixer_report.py`, `test_fixer_metrics.py` and `test_agent_fixer.py` cover the report header, the metrics row and the agent file. `test_ask_cause.py` covers the class of an ask, `test_last_resort.py` the escalations of each kind of block.

## Missed stops
Two stops of the external project's stages on 2026-12-21 and 2026-12-22 (UTC) were not cleared by the fixer. Both are read from the stage `orch.jsonl`, `metrics.jsonl` and `fixes/` folders of that project.

### audit-ui-e2e (stage task-lines, 2026-12-22)
- Evidence: the script step `audit-ui-e2e` reported FAIL twice (`report` rows, reason `report line`). The text is the `ui_e2e_finding` message: a `flags: ui` stage with no end-to-end task.
- Cause: the finding was false. `ui_e2e_finding` called `has_e2e_task` with the recorded audit-fix ids, and a task added by a replan after the fix plan was counted as an audit fix, so the one real e2e task was skipped. The fixer confirmed this with its proof command.
- The fixer ran twice (two `fixer_run` rows, both `needs-lead`). The fixer committed the fix as `066517f6` on the local branch `stage/fix-audit-e2e-skip`. It ended `needs-lead`: installing that branch into the home Claude folder needed approval, and the sync command stopped there.
- C2, does `b003fada` already cover it: yes. `b003fada` (stage later-clear-28, 2026-12-22 04:47 UTC) removed the recorded-ids parameter from `has_e2e_task`, so `ui_e2e_finding` now counts a replanned e2e task unless its file has the `Audit-fix: yes` header. It landed after the second FAIL (03:43 UTC). Not checked: the external task file of that replanned task is no longer in the stage folder, so its header is unverified.
- Not recoverable by the fixer alone: the install approval. A `skip` row for the step follows at 13:43 UTC.
- C3: neither planned change catches it. The driver did not crash, it exited blocked. One more fixer attempt would still meet the install approval; `b003fada` already removed the cause.

### old-form merge step (stage fix-browser-kill-flake, 2026-12-21)
- Evidence: the script step of the old-form merge reported FAIL at 18:12 UTC, reason `no report file written` (`report` row). The driver then logged an automatic retry (`retry` row with `auto`, and an `auto_retry` metrics row at the same time). No other `orch.jsonl` row follows for 3 h 48 min, until a `skip` row at 22:00 UTC that finds every job branch of the merge already merged.
- Cause: the driver stopped after it logged the automatic retry and before it dispatched the retry. The log has no exit record, so the exact crash is unknown. The stage has no `BLOCKED.md`, so the only fixer run (for the ask of task-1, status `fixed`, ended 17:54 UTC) was not started for this step: a retry written inside the driver is not a block exit.
- Recoverable: yes. The later run found the merge done, so no work was lost.
- C3: a restart of a crashed driver would catch it. One extra fixer attempt would not: no open ask reached the fixer.

### Summary
- Planned change 1 (restart of a crashed driver, task-11) catches the old-form merge stop.
- Planned change 2 (one extra fixer attempt, task-12) catches neither stop.
