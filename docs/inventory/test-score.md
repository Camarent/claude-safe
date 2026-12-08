# Test suite score after phase 3 (task-10, read-only)

Stage test-pass/phases/03-speed-ci-score. Read-only scoring of the stage tree at the task-10 job worktree. No test or production file is edited by this task. Evidence comes from docs/inventory/stability-after-phase-3.md (task-9 rerun), the files named per grade, and the commands named per grade.

Sample seed for the assertion-strength check: 20261208 (`random.Random(seed).sample(sorted test_*.py files, 8)` over 656 files).

## Grades

| Dimension | Grade |
|---|---|
| Speed | B |
| Isolation and cleanup | B |
| Determinism | A |
| Assertion strength | B |
| Duplication | B |
| Naming | B |
| Guard coverage of risky seams | C |

## Speed: B

- Evidence: stability doc section 1, `cs-qrun -- scripts/dev.sh test` 65.1 / 68.7 / 70.2 s, 0 failed.
- Evidence: stability doc section 3, `scripts/dev.sh pytest -n auto` 30.49 s pytest time (xdist trial, exit 0 with 13 opt-in skips).
- Evidence: stability doc section 5, serial `--durations=60` sum 52.35 s over 60 entries, top test 2.94 s (test_tmp_leak.py). Before phase 3 the same sum was 109.97 s.
- Evidence: stability doc section 5, `scripts/dev.sh cov` 121.43 s, under the 150 s phase limit.
- Not B+: the default run is still about 65 s wall for 5917 tests, and fixed-interval poll loops remain (see the note below).

Note (not a FIX line, speed is B): fixed-interval poll loops (`time.sleep(0.01)` to `time.sleep(0.05)`) remain in test_codesrv_paths.py (`wait_for_path` helper), test_driver_script.py (pid poll and `/proc` poll loops), test_lsp_pool.py, test_lsp_sync.py, test_qrun.py, test_qrun_postgres.py, and test_provider_vibe.py. Task-2 to task-5 named these as targets; they are poll loops on another process, not sleeps in test bodies. Several are documented as needing a cross-process signal.

## Isolation and cleanup: B

- Evidence: `.claude/tools/tests/conftest.py`, autouse fixture `_scratch_tmpdir`: each test gets its own `TMPDIR` under a per-worker dir, removed in `finally` even when the test fails. `pytest_sessionfinish` removes the session dir.
- Evidence: `.claude/tools/tests/support/tmpdirs.py`, `tracked_mkdtemp` and `tracked_tmpdir` register cleanup for temp dirs made through the helpers.
- Evidence: child processes are reaped through `addCleanup` in test_wave_recover.py (`spawn_session`) and test_wt_merge_lock.py (live holder child); test_driver_script.py kills its grandchild in a cleanup lambda.
- Evidence: stability doc section 4, `ls /tmp | wc -l` 676 before, 679 after; the 3 added entries are not test-owned.
- Not A: the phase 01 task-24 record says 5 files lack a cleanup-on-failure check. Their names are not in this tree, so this grade does not confirm or clear them. Only test_tmp_leak.py has the forced-failure guard (task-8).

## Determinism: A

- Evidence: stability doc section 2, `scripts/dev.sh test --shuffle=11` and `--shuffle=22`: exit 0, 656 files, 0 failed.
- Evidence: stability doc section 1, three default runs, all 0 failed, identical summary.
- Evidence: stability doc section 3, `scripts/dev.sh pytest -n auto` pytest exit 0: 5904 passed, 0 failed, 13 skipped.
- Evidence: the 4 orch tests red in the baseline (docs/inventory/test-baseline-after-phase-2.md) are 0 failed in every run of task-9.

## Assertion strength: B

- Sample (seed 20261208, 8 of 656 files): test_audit_save_reply.py 5 tests / 16 asserts; test_driver_robustness.py 12 / 20; test_generated.py 8 / 13; test_plan_dryrun.py 7 / 14; test_plan_testcmd_probe.py 9 / 15; test_session_fields_wired.py 10 / 19; test_split_plan_files.py 8 / 13; test_webtest_report.py 15 / 15. Method: in each file, `grep -cE '^\s*(async )?def test_'` for tests and `grep -cE '^\s*(self\.assert[A-Za-z]*\(|assert )'` for asserts, run in `.claude/tools/tests`; the counts are lines, so a multi-line assert counts once.
- Every sampled file has at least 1.0 assert line per test (lowest: test_webtest_report.py at 1.0; highest: test_audit_save_reply.py at 3.2). The counts do not show that every single test has an assert.
- Not A: the count is not a check of what each assert compares. The grade rests on counts, not on a read of each assert.

## Duplication: B

- Evidence: a scan of the `def test_` names across the 656 `test_*.py` files counted 5769 unique names, and 30 names defined in two or more files. Command: `grep -hoE '^\s*def test_\w+' test_*.py | sed 's/^ *def //' | sort | uniq -d | wc -l` (30) and `sort -u | wc -l` (5769), run in `.claude/tools/tests`. Same names in different files are not always copies: classes and files differ, so the 30 are a floor to check, not a verdict.
- Not measured: helper duplication (fake git repo setup, project fixtures) was not checked. The grade is for test names only.

## Naming: B

- Evidence: 656 `test_*.py` files, one module per file, and the sampled file names above follow the module they test.
- Not measured: whether each test name states its behaviour (not a read of all 5917 names).

## Guard coverage of risky seams: C

- Evidence: one /tmp guard exists: test_tmp_leak.py (forced-failure, task-8, stability doc section 4). No guard checks for leaked child processes at session end: conftest.py has no check of `/proc` or child pids.
- Risky seams with real child processes and no session-end guard: test_wave_recover.py, test_wt_merge_lock.py, test_driver_script.py, test_qrun_postgres.py (5 `time.sleep(60)` children), test_provider_vibe.py (`time.sleep(10)` child).

FIX: add a session-end check that fails the run when a child process started by a test is still alive: change `.claude/tools/tests/conftest.py` (`pytest_sessionfinish`) and make the child-starting files in the list above use the same helper. One change: a session-end guard in conftest.py, like the /tmp guard in test_tmp_leak.py.

## Skipped and unchecked

- Not run: the full gate set (driver runs it). Only `cs-qrun -- scripts/dev.sh links` is the Test line of this task.
- Not checked: the 5 cleanup-on-failure files of phase 01 task-24 (names not in tree); assertion quality per assert; helper duplication.
