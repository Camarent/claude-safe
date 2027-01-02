---
paths: [agent-pipeline/tools/pipeline/gate_record.py, agent-pipeline/tools/pipeline/gate_keep.py]
summary: when a check of a project need not run: it passed on the same files already, or another check of the same run contains it; what such a pass must share with the run it stands for, and what the record cannot see
---
# gates

## Purpose
One feature meets the same files many times: the preflight on the base, the gate of each task, the comparison on the stage base, each merge, pr-ready, the final test. A check that passed on exactly these files is not run again at the next one, and a check that is part of another one does not run beside it. No model takes part.

## Public surface
- The record ([gate_record.py](../../agent-pipeline/tools/pipeline/gate_record.py)): `cs-qrun` appends one line per run to `gate-runs.jsonl` in the common git folder, so every worktree of the repo shares it. `find_passed` and `passed_gates` look a pass up; `Terms` says what the caller asks of it.
- The plan of a gate run ([gate_keep.py](../../agent-pipeline/tools/pipeline/gate_keep.py)): `plan` splits the checks into `run`, `kept` (an earlier pass stands for it) and `contained` (another check of this run does its work). `lines` are the report lines, `marks` the fields of the metrics record.
- Who asks: the preflight (`branches.py`), the task gate and its comparison on the stage base (`taskgates.py`), the merge gate (`merge_wave.py`), `pr-ready` (`pr_checks.py`) and the final test (`final_check.py`).
- Each check that did not run leaves a `gate_cmd` record with `skipped` and `why` (`kept` or `contained`), and for a kept one `kept_at` and `kept_seconds`, the time and the length of the run that passed. `cs-numbers` adds them up under "Checks not run".

## What a pass must share with the run it stands for

| Part | Rule |
|---|---|
| Files | The same git tree, made from the files on disk, nested repos included. Not the commit: a squash merge makes a new one with the same files |
| Command | The same command text, with or without `cs-qrun` and a plain `sh -c`. The name of a check does not count, since it changes no result |
| `env` | The same `env` of `pipeline.json` |
| Result | Exit code 0. A red, killed or timed-out run, one that could not start, and one with skipped tests or without any test are no pass |
| Files during the run | Unchanged from start to end, and no new untracked file at the end |
| Age | At most `GATE_KEPT_MAX_AGE_S` (24 hours), and not from the future |
| Later runs | No later red run of the command in any form, nor of a check it contains, on the same tree |
| Checkout now | No uncommitted change and no untracked file |
| Folder and PATH | Only at the final test: see below |

- The final test runs with the CI-like PATH, so it finds a check that is green only thanks to a program of this host that CI lacks. It takes a pass only from a run with that PATH in the very checkout it runs in: in practice from an earlier final test, not from a merge.
- Every other step, `pr-ready` too, takes a pass from any checkout of the repo, the worktree of a task included.
- Nothing after a check that has to run is reused in the same gate run, because it may read what that check writes. `pr-ready` looks at the files again before each check instead.
- A red result is never reused: the check runs.
- A run that hides the sign-in folder of a provider counts the same as one that does not. No project check may depend on that folder.

## What the record cannot see
Installed packages and the virtual environment, tool versions, services and databases, environment variables other than `env` and PATH, ignored untracked files, linked repos, the history of the repo (a check that picks its work from a diff against a base), and the clock. Only the age limit bounds these. After such a change, take the pass back by deleting `gate-runs.jsonl`, or switch `gate_reuse` off for the run ([internal settings](settings-internal.md)).

## Invariants and gotchas
- A record that is missing, broken or of an older version without a field that is asked for means that the check runs. It never stops a step.
- `contains` in `pipeline.json` is a statement of the project ([settings](settings.md)). State it only when running the containing check runs every test and step of the contained one with the same inputs. The pipeline never guesses it from the command text, and does not verify it. It holds only within one gate run: the pass of the whole does not count as a pass of the part.
- A pass is reused, so a flaky check that passed once is trusted for the age limit, where a second run might have been red. A later red of it on the same files takes the pass back.
- The comparison of a red merge on the task trees runs only the checks that were red. A project that has all its work in one command gets that whole command again; separate checks make the comparison cheaper.
- `pr-ready` runs its checks without `cs-qrun`, so its own passes are not recorded.

## Depends on / used by
- Depends on: `configuration/gate_runs.py` (the age and the texts), `configuration/project.py` (`gate_parts`), git.
- Used by: `branches`, `taskgates`, `merge_wave`, `pr_checks`, `final_check`, `testrun` (Test lines), `retro/run_numbers.py`.
