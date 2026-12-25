---
paths: [agent-pipeline/tools/pipeline/fixer_hook.py, agent-pipeline/tools/pipeline/fixer_report.py, agent-pipeline/tools/pipeline/fixer_metrics.py, agent-pipeline/tools/fix_report.py, agent-pipeline/agents/fixer.md]
summary: auto-fixer pause hook: when the driver exits blocked with open asks, one fixer session clears the cause, then the driver relaunches
---
# auto-fixer

## Purpose
A stage step can block the driver on a cause the driver cannot pass alone. The driver then writes the block to disk, exits blocked and waits for the lead. The auto-fixer clears that pause without the lead: after a blocked exit with open asks, it runs one fixer session per pause, the session writes one fix report per ask, and the driver is relaunched. The lead gets the asks back only when the fixer cannot fix them, or when a fixed ask blocks again.

## Pause hook (trigger and loop)
- `launch` (`pipeline/fixer_launch.py`) starts the hook for every run in every repo. `wave.py` calls it before `cli_wave.main` for `cs-wave run` and `cs-wave feature` (the `WAVE_MODES`). It runs the driver as a child process with the `ENV_FIXER_CHILD` marker and forwards SIGTERM, SIGINT and SIGHUP to that child. It returns None, and the driver runs in process, for a dry run, a call with no stage name, a child that already has the marker, `--no-fixer`, or the `fixer` setting off. The launcher `scripts/pipeline_auto.py` only sets the permission flags and execs `cs-wave`; it does not start the fixer.
- `supervise` (`pipeline/fixer_hook.py`) runs the driver through `run_driver`. It runs the fixer only when the driver exits with `EXIT_BLOCKED` and `FixerSettings.enabled` is true. The driver and the fixer never run at the same time: `supervise` is sequential.
- Open asks come from `read_open_asks`. It parses the stage's BLOCKED.md with `open_asks` (`pipeline/cli_wave_ask.py`) and keeps the step of each ask whose step the stage knows (the TASKS.md task ids and the steps named in orch.jsonl), each step once, in order. An ask with no known step is dropped; when none is left, it gives `FIXER_FALLBACK_ASK`, so the fixer still runs once. No BLOCKED.md, or a blank one, means no open ask and the blocked code is returned as before.
- `run_fixer` starts one fixer session for all open asks of the stage. Its prompt is `FIXER_PROMPT`; each ask gets a report path from `report_path`.
- After the session, `_run_status` reads the headers of the reports and sets one run status. `record` writes the metrics event (see below). Then `supervise` relaunches the driver.
- Loop stops, and the blocked code goes to the lead, when:
  - an ask returns after a fixer run (`fixed` set): the fix did not clear it;
  - the run status is `needs-lead` or `failed`;
  - an ask has used `max_runs` fixer runs (counted per ask id in `runs`).
- A run with no valid report for one ask has status `failed` (`FIX_RUN_FAILED`); it is not a header word.

## Switches
- `--no-fixer` (`NO_FIXER_FLAG`) is an option of `cs-wave run` and `cs-wave feature`. `scripts/pipeline_auto.py` passes it through unchanged. `launch` reads it and does not start the hook.
- Project key `fixer` (`FIXER_KEY`, in `PROJECT_DEFAULTS` of `pipeline/configuration/defaults.py`), with two settings:
  - `enabled` (`FIXER_ENABLED_KEY`, default on): `false` makes the driver exit blocked as before and no fixer runs.
  - `max_runs` (`FIXER_MAX_RUNS_KEY`): fixer sessions per open ask before the lead is asked.
- `fixer_settings` reads the project key; the `--no-fixer` option wins over it.

## Fixer agent
`agent-pipeline/agents/fixer.md` (`fixer`, sonnet, tools Read, Write, Edit, Bash, Glob, Grep). One session per pause: it reads the block, fixes the cause, writes one fix report per ask and the `backlog.md` line, then the driver is relaunched. It escalates to the lead only for a redesign.
- In-place repair: the fixer repairs the cause where it sits (the job worktree for code, the stage files for a plan cause) and does not rebuild the task. It runs the proof command and writes `fixed` only when that command ran and passed.
- Plan causes: a wrong phase done_when is fixed with `cs-plan amend --done-when`, and the fixer runs the proof command on the new check. A replan goes through `cs-plan replan` with the lesson as its note: the plan files move into a backup folder ([plan_backup.py](../../agent-pipeline/tools/pipeline/plan_backup.py)) and the phase plans again.
- A code fix edits the job worktree and then calls `orch retry`. That retry is refused while the job worktree holds uncommitted tracked edits, unless `--discard` is given, which drops them. Uncommitted edits left by a fix are therefore lost on that flag, or block the retry without it.
- Missing retry: when a fixed ask has no `orch retry` event for its step, the fixer hook writes one ([fixer_retry.py](../../agent-pipeline/tools/pipeline/fixer_retry.py), through `orch retry` with a note marked as the hook's). That retry does not reset the run cap: the fixer runs of the ask still count toward `max_runs`.

## Fix report
- Path: `<stage>/fixes/fix-<ask-id>.md`. The folder is `FIXES_DIR` (`fixes`); the file name is `FIX_REPORT_NAME`. One file per ask.
- Header, first in the file: the fields of `FixHeader` (`ask_id`, `step`, `cause`, `status`, `proof`), read by `parse_header`. Their words are fixed:
  - `cause`: one of `FIX_CAUSES` (`plan`, `code`, `pipeline`, `environment`, `flaky`, `reviewer`, `other`).
  - `status`: one of `FIX_STATUSES` (`fixed`, `partial`, `needs-lead`). `proof` is the command that shows the fix.
- Files line: an optional line right after the five header fields, `files:`, holds the repo-relative paths the fix changed. `report_files` reads it.
- Body: the block, how the cause was found, every changed file with its reason, the verification run and its result, what is left open.

## Committed fixes
A pipeline-cause or code-cause fix edits files. Before this rule, those edits could stay uncommitted in the main checkout. The MAIN-DIRT clear then dropped them, so the retry ran on the old code while the report said fixed. The agent now commits every changed file through `wt.py commit` on the stage branch before `orch retry`, and names the files in the files line. The `wt commit` step stages all changes first, so a mode-only change (a file mode that differs from the index, content unchanged) is committed too.
- The driver check: after a run, `uncommitted` finds each file of the files line that still has a git status entry. A report marked fixed with such a file is set to partial, and `uncommitted_note` names those files in the backlog.md line.
- `tools/fix_report.py` is the agent's entry point. It checks the header and writes the `backlog.md` line.
- Red wave merge: a fixer repair of a red wave merge is closed with `merge_wave.py --close-wave <N> --subject "fix(<area>): <what>" --files <paths>`, not by a retry. It commits only the `--files` paths with the subject, runs the merge gates and the merged-test lines, then records the merge step `merge-wN` DONE. The job branches may already be gone, so the driver resumes from that DONE record.
- A fix-gate ask of wave N counts as closed when its `merge-wN` report is DONE. The fixer hook then writes no retry for that merge step.
- `--close-wave` is BLOCKED, and records nothing, when a wave member is not merged, no `merge-wN` ladder report exists, the main checkout is off the work branch, uncommitted changes lie outside `--files`, the `--subject` is not `<type>(<area>): <what>`, or a git commit fails. A red gate stops it too, and then the wave stays open.

## backlog.md line
One line per fix: date, cause category, one sentence of cause, the report path. `add_backlog_line` (`pipeline/fixer_report.py`) writes the line through the `BacklogStore` of `pipeline/backlog_file.py`, the same store that `cs-backlog add` uses, so the lock and the id rules are shared. It adds the line once per cause: when a line with the same cause already exists, it adds the report path to that line instead of a new one. `add_backlog_line` rejects a line that reports finished work (`reports_finished_work`: `C<n>: DONE`, `PASS` or `MET` with the status right after the label's colon, then at most a full stop and one `[...]` note) with a ValueError, and the `fix_report.py backlog` command exits 1 with the file unchanged.

## Metrics
Each fixer run writes one `fixer_run` row (`EV_FIXER_RUN`) to the stage's metrics log through `record_run` in `pipeline/fixer_metrics.py`. The row holds the stage, the ask ids, start and end, the run status (`fixed`, `partial`, `needs-lead` or `failed`), and tokens and cost when the session reports them. `summary_line` prints the counts for the feature retro, so the retro shows how many blocks the fixer cleared and how many came back to the lead.

## Tests
`agent-pipeline/tools/tests/test_fixer_hook.py` (stub driver and fixer: one pause with open asks starts one fixer run and relaunches the driver; the same ask returning stops the loop; a run with no report counts as failed). `test_fixer_launch.py` covers the child run of `launch`. `test_pipeline_auto_fixer.py` covers `--no-fixer`, and `test_fixer_config.py` the `fixer` project key. `test_fixer_report.py`, `test_fixer_metrics.py` and `test_agent_fixer.py` cover the report header, the metrics row and the agent file.
