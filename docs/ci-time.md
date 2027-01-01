# CI time and recent failures

Research note on workflow `ci` (file `.github/workflows/ci.yml`). Since 2027-01 the static steps below run inside one `scripts/dev.sh check`, two at a time. Data: `gh run list -R <owner>/<repo> --workflow ci --limit 25` (`--workflow` takes the workflow name or file name), `gh run view <id> -R <owner>/<repo> --json jobs`, `gh run view <id> -R <owner>/<repo> --log-failed`, all on the 25 runs up to 2026-12-27 19:48Z.

## 1. Seconds per step, job `checks`

From run 52159964488 (success, `fix(pipeline)` commit). Job total 862 s. Jobs `privacy` 9 s and `secrets` 8 s run in parallel.

| Step | s |
|---|---|
| Set up job | 2 |
| checkout | 2 |
| setup-uv | 1 |
| git identity for tests | 0 |
| `scripts/dev.sh sync` | 1 |
| `scripts/dev.sh lockcheck` | 0 |
| ripgrep and ctags install | 15 |
| gitleaks install | 0 |
| `scripts/dev.sh check` | 22 |
| `dead` gate | 6 |
| `sec` gate | 5 |
| `ccn` gate | 2 |
| `ruffbase` gate | 2 |
| `nolit` gate | 1 |
| `links` gate | 0 |
| shellcheck | 2 |
| hadolint | 1 |
| node test for the UX shots helper | 24 |
| `scripts/dev.sh itest` | 2 |
| `scripts/dev.sh cov --cov-xml coverage.xml` | 766 |
| Codecov upload | 3 |
| post steps and complete | 2 |

`cov` is 89 % of the job. Its test run is the cost; the other steps total about 90 s.

## 2. Failed runs of workflow `ci` (last 25)

23 of 25 runs failed. Every log was retrievable; none `not recoverable`. Runs are grouped when the failing set is equal. Each line names the failing test file, or the failing step.

Group A, 9 runs (52153399365, 52154709597, 52155342568, 52156086296, 52156274417, 52156694881, 52156755298, 52157341024, 52157468331): `test_no_task_waves.py` (test run in `cov`). The docs `practices/orch-pipeline.md` and `modules/fixer.md` hold a retired batch word that the test forbids.

Group B, 2 runs (52151900026, 52153350221): `test_no_task_waves.py`, `test_doc_size.py`, `test_keep_reason_gate.py`, `test_pipeline_readme.py`, `test_fixer_missed_stops.py` (test run in `cov`).

Group C, 2 runs (52147458076, 52147834598): `test_keep_reason_gate.py`, `test_doc_size.py`, `test_pipeline_readme.py`, `test_fixer_missed_stops.py`.

Group D, 2 runs (52143441337, 52145993856): `test_keep_reason_gate.py`, `test_doc_size.py`, `test_pipeline_readme.py`, `test_branch_leak.py`.

Group E, 3 runs (52143655696, 52145020590, 52145577524): `test_keep_reason_gate.py`, `test_doc_size.py`, `test_pipeline_readme.py`.

Group F, 1 run (52143083208): `test_keep_reason_gate.py`.

Group G, 1 run (52142613844): `test_keep_reason_gate.py`, `test_branch_leak.py`.

Group H, 1 run (52138218864): `test_module_shape.py`, `test_keep_reason_gate.py`.

Group I, 1 run (52131764195): `test_plan_check_worktree_path.py`, `test_module_shape.py`, `test_keep_reason_gate.py`, `test_foreign_repo.py`.

Group J, 1 run (52162133973, `build(deps-dev)` bump, latest): step `checks`, mypy `arg-type` error in `agent-pipeline/tools/pipeline/configuration/literals.py`.

Causes, one line each:
- `test_keep_reason_gate.py`: a `# noqa: BLE001` suppression in `agent-pipeline/tools/tests/test_slot_scheduler.py` has no keep reason.
- `test_doc_size.py`: the pipeline doc holds more than its list heading.
- `test_pipeline_readme.py`: the glossary term for the old batch name has no entry.
- `test_fixer_missed_stops.py`: a section does not name both merge asks.
- `test_no_task_waves.py`: a retired batch word or batch merge id in `orch-pipeline.md` and `fixer.md`.
- `test_module_shape.py`: import cycle `pipeline.plan_files` with the reader of the old plan form (removed since) and `plan_files.py` over the line limit (549 and 578 lines in two runs).
- `test_branch_leak.py`: file holds only pytest-style functions; the unittest runner runs 0 tests and reports FAILED.
- `test_plan_check_worktree_path.py`: `test_stage_result_same_under_worktree_path`: the prereq warning differs between the plain and the worktree path.
- `test_foreign_repo.py`: file reported FAILED; the log does not name the failing case.
- mypy: `literals.py` tuple type is `list[...]`, expected `Iterable[tuple[...]]`.

## 3. Flakes and real failures

Real, deterministic (same failure on every run it touched, fixed by a later doc or code change): `test_no_task_waves`, `test_doc_size`, `test_pipeline_readme`, `test_fixer_missed_stops`, `test_keep_reason_gate`, `test_module_shape`, `test_branch_leak`, and the mypy error. The last run of Group A and the success at 19:30 show the doc and suppression fixes landed.

Flake suspects (not proven, no rerun on the same commit):
- `test_plan_check_worktree_path.py`, one failure in 23 runs. Output differs by path, so it is path-dependent, not random. Treat as real until a rerun says otherwise.
- `cov` step coverage combine: `Combined 0 files, N files errored` with `no such table: coverage_schema` in run 52131764195 (5 files) and 52143083208 (2 files). Parallel test processes write coverage data into one shared `/tmp/ptest-cov-*` directory, and some data files are unreadable. Infrastructure race; it did not fail the job alone, but it hides coverage.

No test passed on one run and failed on the next for the same commit in this data.

## 4. Tests that need one job

These tests depend on what the `checks` job installs or sets up, so they cannot run in another job:
- `test_gate_hygiene.py` (`test_fake_key_in_changed_file_is_a_finding`, `test_temp_copy_is_removed`) and `test_gate_secrets_binary.py`: `requires_binary("gitleaks")`. The gitleaks install step of `checks` provides the binary; without it they skip.
- Tests that match `ctags` or `rg` (grep match, not verified to need the binary): `test_lsp.py`, `test_lsp_offline.py`, `test_ask_code_flow.py`, `test_shellwords.py`, `test_localdev_paths.py`, `test_workflow_pins.py`. The ripgrep and ctags install step provides them.
- Tests that commit to git need the `git identity for tests` step.
- The `cov` step merges coverage from every test process in one job; no other job sees the total. Fixed by section 5: the shards keep their data, and job `checks` combines it.

## 5. Shard split of the coverage tests

Job `cov-shard` (matrix of 5) runs `scripts/dev.sh cov --shard` with its shard number, out of 5, and `--data-keep DIR`, and uploads its coverage data. Job `checks` needs all shards, runs the static steps, then `scripts/dev.sh cov --combine` applies the pyproject floor and writes `coverage.xml`; its last step fails when any shard failed or was skipped.

Expected wall time, from the step times in section 1 (estimate: the shards are balanced by file size, not by measured test time; the real time shows on the stage PR):

| Job | Steps | s |
|---|---|---|
| `cov-shard`, each of 5 | set up, checkout, uv, identity, sync, ripgrep and ctags, gitleaks (about 23 s), shard tests (766 / 5 ≈ 153 s), upload | 180 |
| `checks`, after the shards | set up and installs (about 21 s), static steps (check 22, dead 6, sec 5, ccn 2, ruffbase 2, nolit 1, links 0, shellcheck 2, hadolint 1, node 24, itest 2), download, combine (about 20 s), Codecov upload 3, post steps 2 | 118 |
| Slowest path, `cov-shard` then `checks` | | 298 |

Old total was 862 s, so the slowest path is 298 s, under the half-of-old-total bound of 431 s. Job `secrets` and job `privacy` run in parallel as before.
