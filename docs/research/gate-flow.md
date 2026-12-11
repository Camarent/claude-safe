# Gate flow: final-test and pr-ready (item 28)

Research only. No code changed. Source: the phase code of the stage pipeline, and the logs of one finished stage.

## C1: which gate commands each run repeats, and in what order

- **final-test** (step built in `_final_test_step`, `agent-pipeline/tools/pipeline/phases_test.py`) is a script step: `audit/final_check.py` (`main`). It runs `commands(cfg, repo, merge=True, final=True)`: `gates`, then `gates_merge`, then `gates_final` (all via `_gates`), then every `each` command (`_each_cmds`). Commands run through `run_all` in config order; a group named by `GATE_PARALLEL_KEY` runs its members concurrently. Each command runs as `sh -c <cmd>` under `qrun.py` (`QRUN`, `_run_once`), so `gate_record` logs every run.
- **pr-ready** (`_ready_rounds` in `agent-pipeline/tools/pipeline/phases.py` calls the script `pr-ready`; the gate work is `ready_text` in `agent-pipeline/tools/pipeline/pr_ready.py`, which calls `_gates_gate` in `agent-pipeline/tools/pipeline/pr_checks.py`). `_gates_gate` runs `all_gates_of(cfg)` (= `gates_of`, `merge_gates_of`, `final_gates_of`, in `agent-pipeline/tools/pipeline/configuration/project.py`), then the CI run lines from `ci_commands`. It runs each as `sh -c` directly through `_red_gate` (one retry on red, plus a flake check via `_settles_alone`). It does not use `qrun.py` and does not write a gate-run record.
- Difference of gate sets: final-test runs `each` and not the CI lines; pr-ready runs the CI lines and not `each`. Both run `gates`, `gates_merge` and `gates_final`.
- Order inside one stage (`final_phases` in `agent-pipeline/tools/pipeline/phases.py`): `_test_phases` (final-test, then final-test-rerun on a moved head, then triage, fix round, final-test-2) -> web tests -> audits and docs (`audit_phases`) -> `_FINAL_BUILDERS`, which starts with `_bump_and_ready` (version-bump commit, then pr-ready rounds). So pr-ready always runs after the last final-test run, and after the version bump.

## C2: one finished stage, `auto-fixer`

Path: `.work/auto-fixer` (under the repo root) (newest folder with `final-test` and `pr-ready` in `orch.jsonl`; `metrics.jsonl` has `gate_cmd` records of kind `full`).

- Both ran. final-test (a105) FAIL at 1796878998 (`cov` red, 5 of 6). final-test-rerun (a128) DONE at 1796879742 ("6 of 6 commands passed"). pr-ready (a133) BLOCKED at 1796880173 (CI red), retry, pr-ready (a134) DONE at 1796880613 ("6 command(s) green").
- Between final-test-rerun and pr-ready: merge-w7 and pr-push-w7 (before the rerun), task-9 fix rounds (between final-test and the rerun), then the commit `chore(release): v0.6.2` (`f54fd0c4`, changes `pyproject.toml`, `uv.lock`, `CHANGELOG.md`) at 1796879899, which is the version-bump. No docs step ran in that window (final-docs not in the events).
- Tree hash: not the same. The version-bump commit changed the tree after the rerun. pr-ready ran on the newer tree; the second pr-ready run reran the six commands on that tree. The logs do not record tree hashes; the tree change is shown by the commit.
- pr-ready's gate runs left no `gate_cmd` record in `metrics.jsonl` (the last `full` records are the rerun at 1796879742).

## C3: does gate_record already hold a pass that pr-ready could reuse

Yes, in the record log, but pr-ready does not read it. `gate_record.record` (called from `qrun.py` `_record_run`) writes one line per qrun run, keyed by `cmd_key` (argv with `cs-qrun`/`qrun.py` and `--` stripped) and tree hash. final-test's commands run through `qrun.py`, so every `gates`, `gates_merge`, `gates_final` and `each` command of final-test has a record. The argv is `["sh", "-c", cmd]`, the same key as the pr-ready run of that command, so `find_passed` would match. Today `find_passed` is called only by `merge_wave.py` (merge gate) and `testrun.py` (test cache). `_gates_gate` does not call it. CI run lines are never recorded (not run through qrun).

## C4

REPEAT: REAL
