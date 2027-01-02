---
paths: [agent-pipeline/tools/pipeline/gate_record.py, agent-pipeline/tools/pipeline/gate_tree.py, agent-pipeline/tools/pipeline/gate_keep.py]
summary: when the checks of a project need not run: one earlier gate run finished green with them on the same files, or another check of the same run contains it; what such a pass must share with the run it stands for, and what the record cannot see
---
# gates

## Purpose
One feature meets the same files many times: the preflight on the base, the gate of each task, the comparison on the stage base, each merge, pr-ready, the final test. When one earlier gate run finished green with the checks of a step on exactly these files, the step runs none of them again. A check that is part of another one does not run beside it. No model takes part.

## Public surface
- The record ([gate_record.py](../../agent-pipeline/tools/pipeline/gate_record.py)): `cs-qrun` appends one line per command to `gate-runs.jsonl` in the common git folder, so every worktree of the repo shares it. `record_finished` appends one line when a whole gate run of the driver ended green. `passed_run` looks up that line for a gate, `find_passed` the pass of one Test line; `Terms` says what a gate asks beside the files.
- The plan of a gate run ([gate_keep.py](../../agent-pipeline/tools/pipeline/gate_keep.py)): `plan` splits the checks into `run`, `kept` (an earlier finished gate run stands for it) and `contained` (another check of this run does its work). `lines` are the report lines, `marks` the fields of the metrics record. `begin` starts a gate run: it notes the files and the length of the record and gives the run an id. `finish` writes the line of a green one.
- Who asks: the preflight (`branches.py`), the task gate and its comparison on the stage base (`taskgates.py`), the merge gate (`merge_wave.py`), `pr-ready` (`pr_checks.py`) and the final test (`final_check.py`).
- Each check that did not run leaves a `gate_cmd` record with `skipped` and `why` (`kept` or `contained`), and for a kept one `kept_at` and `kept_seconds`, the time the gate run finished and the length of the check in it. A contained one has no `rc`, because the check that contains it may be red. `cs-numbers` adds them up under "Checks not run".

## All or nothing
A gate run is kept whole or runs whole, in its order. Only one line of the record stands for it: the one that says that an earlier gate run finished green. Passes of single checks, also of the same gate run, stand for nothing.

The line is written when every exit code was 0 and the record shows each command of the list green on the files of the start, each unit after the last run of the units before it. So the rerun of a flake counts only when the checks after it passed again too. A red, killed or partial run leaves no line.

The line holds the commands in their order and which of them ran together. It stands for a run of the same list. When no check had to run again, it also stands for the beginning of the list: those checks passed before anything later in the list could write. Any other list runs, also the same commands in another order. The comparison on the stage base asks for the whole list, task checks first, as the merge runs it.

The reason is what a check writes into ignored folders. Say `build` fills `dist` and `test` reads it. The files go from a bad state to a good one and back. If `build` stood on its old pass from the bad state and only `test` ran, it would read the `dist` of the good state and be green.

The price: a merge runs the task checks again before the merge checks, also when the worktree of the only task had the same files. A merge check that lists the others in `contains` avoids that.

## What a pass must share with the run it stands for

| Part | Rule |
|---|---|
| Who ran it | A gate step of the driver: the preflight, a task gate, the comparison on the stage base, a merge or the final test with a stage. A run of a session, a `done_when` command and a `cs-qrun` inside a check are recorded for the numbers, but stand for no gate |
| Where it ran | The top folder of the checkout. A run in a folder below it may be another check with the same command text |
| Files | The same git tree, made from the files on disk ([gate_tree.py](../../agent-pipeline/tools/pipeline/gate_tree.py)), nested repos included. Not the commit: a squash merge makes a new one with the same files |
| Commands | The same list, or the beginning of it, in the same order and the same `parallel` groups. Each with the same text, with or without `cs-qrun` and a plain `sh -c`. The name of a check does not count, since it changes no result |
| `env` | The same `env` of `pipeline.json` |
| Result | Exit code 0 of each. A red, killed or timed-out run, one that could not start, and one with skipped tests or without any test are no pass |
| Files during the run | Unchanged from start to end, and no new untracked file at the end |
| Age | At most `GATE_KEPT_MAX_AGE_S` (24 hours), and not from the future |
| Later runs | No later red run of one of the commands in any form, nor of a check it contains, on the same tree, by a session or `pr-ready` too, also beside the gate run. No later line of the record that cannot be read: it may have been such a red. A red whose line could not be written (a failed write, a killed `cs-qrun`) is not seen: the older gate run then stays valid until its age ends |
| Checkout now | No uncommitted change and no untracked file |
| Submodules | Clean at the run and now: no changed or untracked file and no other commit in any submodule that git lists, at any depth and in any folder. The same ones checked out |
| Folder and PATH | Only at the final test: see below |

- The final test runs with the CI-like PATH, so it finds a check that is green only thanks to a program of this host that CI lacks. It takes only a gate run with that PATH in the very checkout it runs in: in practice from an earlier final test, not from a merge.
- Every other step, `pr-ready` too, takes a gate run from any checkout of the repo, the worktree of a task included.
- A red result is never reused: the check runs.
- A run that hides the sign-in folder of a provider counts the same as one that does not. No project check may depend on that folder.

## What the record cannot see
Installed packages and the virtual environment, tool versions, services and databases, environment variables other than `env` and PATH, ignored untracked files, linked repos, the history of the repo (a check that picks its work from a diff against a base), and the clock. Only the age limit bounds these.

- **Repos that git does not list.** A repo inside the checkout that is no registered submodule counts only when the folder search finds it: at most `NESTED_REPO_MAX_DEPTH` (3) folders deep, and not in `vendor`, `dist`, `target`, `node_modules`, `.venv`, `.cache`, `__pycache__`, `.code-index` or a work folder of the pipeline. An ignored repo in such a folder may be at another commit without a new run.
- **File modes.** With `core.fileMode=false`, git does not report a changed mode, so the record does not see it.
- **Outputs.** A gate run that is kept does not write its outputs again. A step that reads them finds what is on disk, perhaps of other files.
- **Test lines.** The rules here cover checks. The Test lines of the tasks, also of the merged ones at the final test, have a rule of their own (`testrun.py`): each line alone, and a pass of any recorded run counts. Of the table, the rows on who ran it, where it ran, the checkout now, and folder and PATH do not hold for them.
- **The `cov` check of `pr-ready`.** It runs with the CI-like PATH there, but a pass with any PATH stands for it.
- **Records from before this version.** They hold no finished gate run, so they stand for no gate. For a Test line they still count up to the age limit, though they do not say whether the files changed during the run, and a run with skipped tests was recorded as green then. In a repo with submodules they do not count either, because the name of the files now says which submodules are checked out: each Test line there runs once more after the update.
- **A forged record.** A session outside a sandbox can write the file, or set the variables of a gate step. The rule on who ran a check stops mistakes, not intent.

After such a change, take the pass back by deleting `gate-runs.jsonl`, or switch `gate_reuse` off for the run ([internal settings](settings-internal.md)).

## Invariants and gotchas
- A record that is missing, broken or of an older version without a field that is asked for means that the checks run. It never stops a step. A last line that was cut off is ended before the next record is written, so that one stays readable.
- `contains` in `pipeline.json` is a statement of the project ([settings](settings.md)). State it only when running the containing check runs every test and step of the contained one with the same inputs. The pipeline never guesses it from the command text, and does not verify it. It holds only within one gate run: the pass of the whole does not count as a pass of the part. The containing check runs at the place of its first part, because a check after that place may need what the part writes.
- A pass is reused, so a flaky check that passed once is trusted for the age limit, where a second run might have been red. A later red of it on the same files takes the pass back.
- The comparison of a red merge on the task trees runs only the checks that were red. A project that has all its work in one command gets that whole command again; separate checks make the comparison cheaper.
- `pr-ready` runs its checks without `cs-qrun`. It records its red runs, which take earlier passes back, also one that is green on its retry. It records no passes.

## Depends on / used by
- Depends on: `configuration/gate_runs.py` (the age and the texts), `configuration/project.py` (`gate_parts`), git.
- Used by: `branches`, `taskgates`, `merge_wave`, `pr_checks`, `final_check`, `testrun` (Test lines), `retro/run_numbers.py`.
