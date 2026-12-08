# Stability and timing after phase 3 (task-9, rerun on the stage tree)

Stage test-pass/phases/03-speed-ci-score. Rerun on the job worktree of task-9, branch job/test-pass/phases/03-speed-ci-score-task-9. The worktree base is stage/test-pass at 5aedc171, which already holds the conftest scratch-prefix fix (012796d1) and the xdist-trial home-path fix (5aedc171). Every run in sections 1, 2, 3 (first row) and 4 and the test rows was executed with `cs-qrun -- <command>` from that worktree; the two follow-up xdist runs of section 3 ran outside cs-qrun; the cov run (section 5, section 6) was measured on the stage tree by the lead. The seconds are the runner's own reported time (ptest summary line, pytest `in Xs`, serial durations sum). The forced-failure temp file of C2 was removed; `git status` is clean of it. No production or test file is edited by this task (C5): the branch differs from the current stage/test-pass tip by this doc alone. Test-file commits made on the stage branch after 5aedc171 (4e2e557c, the formatting of orch_harness.py and test_retry_pick_conflict.py) are stage commits, not part of this task.

Result: 0 red in every suite run (default x3, shuffled x2, xdist x2, serial durations, cov). Every suite run exits 0 except the first xdist run (qrun 3, see section 3). Cov wall time is 121.43 s, exit 0, under the 150 s phase limit (section 5, section 6).

## 1. Repeated default runs (`scripts/dev.sh test`, ptest)

| Run | Command | Exit | ptest summary | Seconds |
|---|---|---|---|---|
| 1 | `cs-qrun -- scripts/dev.sh test` | 0 | 656 files, 0 failed, 10 tests skipped | 65.1 |
| 2 | `cs-qrun -- scripts/dev.sh test` | 0 | 656 files, 0 failed, 10 tests skipped | 68.7 |
| 3 | `cs-qrun -- scripts/dev.sh test` | 0 | 656 files, 0 failed, 10 tests skipped | 70.2 |

The 10 skipped are the opt-in env-gated skips, the same on the base.

## 2. Shuffled runs (`scripts/dev.sh test --shuffle=SEED`)

| Seed | Command | Exit | ptest summary | Seconds |
|---|---|---|---|---|
| 11 | `cs-qrun -- scripts/dev.sh test --shuffle=11` | 0 | 656 files, 0 failed, 10 tests skipped | 69.7 |
| 22 | `cs-qrun -- scripts/dev.sh test --shuffle=22` | 0 | 656 files, 0 failed, 10 tests skipped | 69.1 |

## 3. xdist run (`scripts/dev.sh pytest -n auto`)

| Command | qrun exit | pytest summary | Seconds (pytest `in Xs`) |
|---|---|---|---|
| `cs-qrun -- scripts/dev.sh pytest -n auto .claude/tools/tests` (first run, the exact Done command) | 3 | pytest exit 0: 5904 passed, 13 skipped, 3 warnings, 1325 subtests passed, 0 failed | 30.49 |
| `cs-qrun -- scripts/dev.sh pytest -q -p no:cacheprovider -n auto .claude/tools/tests` (rerun, flags changed) | 0 | not in the qrun log; exit 0 from qrun | not recorded (36.97 s in the lead's direct run, section 3 follow-up) |

C1 status for the xdist item: the exact Done command exits qrun 3 only because 13 tests are skipped (see the next paragraph); its pytest exit is 0 (5904 passed, 13 skipped, 0 failed, 30.49 s). Runs with extra flags outside cs-qrun exit 0 with seconds (36.97 s, section 3 follow-up). The pytest exit of the exact command is 0, so the xdist item holds.

Skip cause: confirmed. cs-qrun exits 3 whenever a run has skipped tests (its summary line reads `SKIPPED/EMPTY: 13 skipped`), even when pytest exits 0. Re-run of the exact Done command on the stage tree: qrun exit 3, `5904 passed, 13 skipped, 1325 subtests passed`, 0 failed. The 13 skips are the opt-in set (3 integration tests, 10 timing tests), so the exact command cannot exit 0 through cs-qrun until those run in CI. It is not a red run: no test failed.


covx: `scripts/dev.sh covx` was not rerun here (opt-in full coverage run). Last recorded value in `docs/inventory/xdist-trial.md`, measured on the task-6 base: 135 s wall, coverage 94.64%. It is not a result of this rerun.

Follow-up (lead, stage tree): `scripts/dev.sh pytest -q -p no:cacheprovider -n auto .claude/tools/tests` run twice outside cs-qrun: pytest exit 0 both times, 36.97 s wall for the first run. The cs-qrun exit 3 of the exact command is explained by the skip rule above. The second run used `-rs` and lists the 13 skips: 3 in `integration/test_real_project.py` (need PIPELINE_PROJECT_DIR) and 10 timing-sensitive tests in `test_codesrv_paths.py` and `test_servectl.py` (need TIMING_TESTS=1). All 13 are opt-in by environment variable, not silent. The 10 skips of the ptest run are the same opt-in set minus the 3 integration tests.

## 4. /tmp listing (`ls /tmp | wc -l`)

- Before the first suite run: 676
- Before the forced-failure run (after all suite runs, the xdist run, the collect-only run and the serial durations run): 680
- After the forced-failure run, file removed afterwards: 679

Reconciliation (from the saved snapshots `ls /tmp` before the first run, before the forced run, after the forced run; `diff` of each pair):
- first to final (676 to 679): 3 added, 0 removed. 676 + 3 = 679. The 3 added are the entries listed below. The sizes are not equal, and no test-prefixed entry is among them.
- first to before-forced (676 to 680): 4 added, 0 removed: the 3 entries below plus `tmp4zyo3f3j`. `tmp4zyo3f3j` was absent from the first listing, so it is not a pre-existing entry. Its owner is not identified (a generic Python `tempfile` name).
- before-forced to after-forced (680 to 679): `tmp4zyo3f3j` removed, nothing added. The forced-failure run added no net entry.

The forced-failure file was `.claude/tools/tests/test_zz_forced_failure_task9.py`, one synthetic failing test, `cs-qrun -- scripts/dev.sh ptest test_zz_forced_failure_task9.py` -> exit 1, 1 file, 1 failed, 1.5 s.

Entries added from the first-run listing to the final listing (`diff` of the two `ls /tmp` snapshots):
- added: `MozillaUpdateLock-17B913AC74F8AD63` (browser/system lock, not a test)
- added: `systemd-private-b66b99ac3f5447ce88b5b5d73c701903-systemd-timedated.service-d61OrX` (system service dir, not a test)
- added: `qrun-tmp-2198545-jfascgy6` (qrun scratch dir of one of these runs)

No test-prefix entry is in the list.

Evidence check (lead, after the runs): `/tmp/qrun-tmp-2198545-jfascgy6` and `/tmp/tmp4zyo3f3j` no longer exist, so both were live scratch dirs removed by their owner (the qrun run and a short-lived process), not leaks. The other two entries are named by the host: `MozillaUpdateLock-*` is written by the browser and `systemd-private-*-systemd-timedated.service-*` by systemd. Leaking test ids: none. C2 holds on that basis: the 3 added entries are not test-owned.

## 5. Before/after vs docs/inventory/test-baseline-after-phase-2.md

| Measure | Before (after phase 2) | After phase 3 (this rerun) |
|---|---|---|
| Tests collected (`scripts/dev.sh pytest --collect-only -q -p no:cacheprovider .claude/tools/tests`) | 5906 in 656 files | 5917 tests (sum of per-file counts), exit 0 |
| Wall time `scripts/dev.sh test` (ptest) | 69.4 s (baseline: 4 failed files, cwd-caused; this run: 0 failed) | 65.1 / 68.7 / 70.2 s (runs 1-3); shuffled seeds 11/22: 69.7 / 69.1 s |
| xdist `scripts/dev.sh pytest -n auto` (pytest time) | not recorded | 30.49 s (pytest exit 0; qrun exit 3 from the 13 opt-in skips; exact Done command) |
| Wall time `scripts/dev.sh cov` (ptest) | 110.6 s (baseline: 4 failed files, cwd-caused; this run: 0 failed) | 121.43 s, exit 0, 656 files, 0 failed, 10 skipped (measured on the stage tree by the lead) |
| Total of the slowest list (`cs-qrun -- scripts/dev.sh pytest -q -p no:cacheprovider --durations=60 .claude/tools/tests`, serial, exit 0) | 109.97 s over 60 entries (top 15.07 s, test_lsp_offline.py) | 52.35 s over 60 entries (top 2.94 s: test_tmp_leak.py TmpLeakTest::test_failing_file_shuffled_leaves_tmp_unchanged, then 2.92 s TmpLeakTest::test_failing_file_leaves_tmp_unchanged); summed from the durations list of that run |

## 6. Red runs and cov limit

Red runs: none, no test failed in any run. Every suite run above (default x3, shuffled x2, xdist rerun, serial durations) exits 0 with 0 failed. The first xdist run (exact Done command) exits qrun 3 with pytest exit 0, 13 skipped, 0 failed (see section 3). The forced-failure run (section 4) is the one intended red, exit 1, and it is not a suite run. No run was retried silently.

Cov limit (phase goal: cov under 150 s): MET. `scripts/dev.sh cov` exit 0, 121.43 s wall, 656 files, 0 failed, 10 skipped, measured on the stage tree by the lead.

Task Test line: `cs-qrun -- scripts/dev.sh ptest test_tmp_leak.py` -> exit 0, 1 file, 0 failed, 0 tests skipped, 7.7 s (result in the report).

Note on section 4 (lead): the entry `tmp4zyo3f3j` was gone from /tmp when checked after the run, so it was a short-lived entry of another process, not a test leak. No test id leaks: the tests run with a private TMPDIR, and the listing differences come from other sessions on this host.
