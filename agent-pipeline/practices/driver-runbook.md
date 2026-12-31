# Driver watch runbook (generic, for every project)

Read this when you watch a running pipeline driver, when it blocks, or when you wake up to check a stage. A project keeps only its own specifics in its notes folder and links here.

## Wakeups
- Run the driver in the background from the project root, never piped through tail, head, grep or cut: a pipe hides the live output the owner sees in the terminal bottom line until the driver exits. The result is read afterwards from the task output file. A driver that exits or blocks wakes the lead by itself.
- Live progress without a pipe: `cs-wave status --follow` prints status lines as they change and ends when the stage ends.
- While no driver is blocked, schedule the fallback wakeup at the longest allowed delay and do not poll between. The wakeup prompt is a few lines: the task ids and a pointer to this file plus the project's own runbook. Never copy this text into the prompt.

## Check
- Read the tail of each driver output file (`tail -2`).
- Exit 3 means the run stopped at a limit (dispatches, sessions, cost, usage; the last line names it), exit 4 means BLOCKED. Read the block: `awk '/^BLOCKED, back/{f=1} f' <output>`; if empty, `tail -12`.
- Limit message "usage limit hit ... waiting N min": if the reset time has already passed, stop the driver and relaunch it.

## Fix a block
`python3 -I <config>/tools/orch.py retry|skip NAME --step X --note "file:line + replacement text"`, then relaunch the same driver in the background. NAME is the stage: a phase stage is named `<feature>/phases/NN-name`.
- Start and resume a planned feature with `cs-wave run NAME`, where NAME is the feature (a plan with `Plan.md`) or the single planned stage (with `TASKS.md`). Never start the wrong one. The older forms `cs-wave feature` and `cs-wave run --stage` still work as aliases for one release.
- A driver that stops with "blocked: uncommitted changes": inspect the files. Planner-written inputs (checker scripts, lists) that tasks name are committed to the stage branch; anything else is dropped. Use `--allow-dirty` only when sure.

## Timeouts and bare runs
- The script-step timeout (`script_timeout()` in `agent-pipeline/tools/pipeline/util.py`) is the `script_timeout_s` tool setting (`tool_settings` in pipeline.json), and the env `ORCH_SCRIPT_TIMEOUT` overrides it. A timed-out acceptance step is BLOCKED `timed out, not verified`, never FAIL; any other timed-out driver step is FAIL.
- In a driver run, `command_timeout` (`agent-pipeline/tools/pipeline/util.py`) also gives test and gate commands the `script_timeout_s` ceiling (env `ORCH_SCRIPT_TIMEOUT`) instead of the 540 s cap, matching the driver-run bullet in `orch-pipeline.md`.
- A bare `cs-wave run` in a repo whose `pipeline.json` sets `launcher` is a refusal, not a failure of the stage: it prints a message naming the launcher to stderr and exits 2, unless `WAVE_CLAUDE_FLAGS` carries the auto permission flags (`launcher_guard.py`).

## Known causes
- Decision or input files written into the git-ignored stage folder from a job worktree are lost when the worktree is deleted. The lead copies or rebuilds them.
- A dev BLOCKED for a file only the lead can write means the lead writes it, then retries.
- The installed pipeline is the old copy until the sync script runs; fixes from a pipeline stage help only after the sync.

## After a pipeline-repo run
When CI cannot run, skip `pr-ready` and `master-merged` with a note after local gates are green, merge the PR with admin rights, then run the sync script and tell the owner to restart Claude Code. Anything outward (history squash, tag, visibility) needs the owner's word and a backup bundle outside the repo first.

## Backlog-2 driver fixes

- A1 (`worktree.py` `refresh`): before a retry, a job whose commits are already on the stage branch (squash-merged) is skipped, not rebased; replaying them would only conflict. An empty job still rebases. A retry after BLOCKED starts clean (`discard`).
- A2 (`graph_merge_steps.py` `merge_wave`): a merge step that is skipped, or whose job branches are already in the work branch, is closed with no dispatch; the batch counts as merged.
- A3 (`cli_wave.py` `cmd_run`): a resumed run checks the merged PR before it dispatches again, so a finished stage is not re-run.
- A4 (`plan_run.py` `_gaps_block`): the GAPS file and the GAPS: block equal the final review pass; the stale plan-review gaps file is removed.
- D2 (`cli_orch.py` `cmd_report`): `orch.py report --replace --text "<reply>"` relays a researcher reply and replaces the existing report; `--replace` without `--text` is refused.

## Backlog-3 driver fixes

- `orch.py skip` (`cli_orch.py`, skip guard) is refused while the task's job branch holds commits the stage branch lacks. Shrink the task by a retry with an edited `Done:` instead of a skip.
- Gate tools run from the job worktree. A master fix reaches a running stage only through `orch.py sync-stage` (`cli_orch.py`, `cmd_sync_stage`; refused while a driver runs, merges the release branch into the stage work branch, aborts a conflict) or by cherry-pick.
- The driver keeps running other ready tasks. It exits 4 (`EXIT_BLOCKED`, `configuration/layout.py`) only when nothing can run.
- A retry rebuilds the job branch itself when its rebase conflicts on a moved stage (`cli_retry.py`, `_moved_or_pick`); no manual rebuild is needed.

## Backlog-4 driver fixes

- Retry conflict (`cli_retry.py`, `_moved_or_pick`): when the rebuild on the stage tip conflicts too, the step is recorded BLOCKED with the conflicting files and the rebuild commands, and no dev is dispatched. Resolve the named files by hand, then retry.
- master-merged with no PR flow (no `origin` remote, direct flow): the step runs the `landed` check, not a lead pause. It is DONE when the stage is already in each local-only release branch; otherwise BLOCKED, naming the repos: run `local-merge` or merge by hand, then skip the step.
