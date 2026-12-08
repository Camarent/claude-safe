# pytest-xdist trial (task-6)

## Dependency

- `pytest-xdist` (dev group in `pyproject.toml`, locked in `uv.lock` 3.8.0). Licence: MIT (`License-Expression: MIT` in the installed package metadata). Justification: runs the pytest suite in parallel workers for the opt-in `scripts/dev.sh covx` case; no runtime code depends on it.
- `execnet` 2.1.2 (transitive dependency of `pytest-xdist`, locked in `uv.lock`). Licence: MIT (`License-Expression: MIT` in the installed package metadata).
- Lockcheck: `scripts/dev.sh lockcheck (with UV_PROJECT_ENVIRONMENT set to the main checkout's .venv)` exits 0 (`rc=0`).

## Command under trial

- `scripts/dev.sh covx`: `pytest -q -n auto --cov --cov-report=term-missing:skip-covered`, coverage combined by xdist. `cov` and `test` stay on ptest.

## Measurements

Measured in the task-6 job worktree (`job/test-pass/phases/03-speed-ci-score-task-6`), each run as `cs-qrun -- <command>` with wall seconds from the shell:

| Command | Wall seconds | Coverage | Red files |
|---|---|---|---|
| `scripts/dev.sh cov` (ptest) | 111 (ptest summary: 105.6 s, 655 files, 4 failed, 10 skipped) | 95% TOTAL (pytest-cov ratchet 90% passed) | test_lead_returns.py, test_retry_pick_conflict.py, test_orch_name.py, test_skip_timed_out.py |
| `scripts/dev.sh covx` (xdist) | 135 (pytest: 21 failed, 5875 passed, 13 skipped) | 94.64% (Required test coverage of 90.0% reached) | the 4 cwd-caused files above plus test_codesrv_nav.py, test_local_nav_route.py, test_local_paths.py |
| `scripts/dev.sh pytest -n auto` | 98 (pytest: 21 failed, 5875 passed, 13 skipped) | n/a | same 7 files as covx |

Reference for the time limit: the after-phase-2 baseline in `docs/inventory/test-baseline-after-phase-2.md` (cov 110.6 s by ptest in a task-1 worktree, same 4 cwd-caused red files).

## Decision

xdist is not adopted for `cov`. `covx` stays an opt-in command. Reason: of the three conditions (covx under 150 s, green, coverage not lower than cov) only the first holds (135 s < 150 s); the xdist runs are not green (21 failed vs 4 under ptest cov: 10 cwd-caused entries in the 4 files plus 11 socket-path entries, all listed below) and covx coverage 94.64% is lower than cov 95%.

## Order and socket-path failures

Seen in both xdist runs (`covx`, `pytest -n auto`), not present in the ptest cov run; listed, not fixed here. The `covx` run reports 21 failed: 18 `FAILED` lines plus 3 `SUBFAILED` subtests, all listed below (10 cwd-caused + 11 socket-path = 21).

Socket-path failures (11): unix-socket path failures under the long job-worktree path plus xdist worker tmp (`OSError: AF_UNIX path too long` on `srv.bind`, `BrokenPipeError`, socket file missing after start):

- test_codesrv_nav.py::SubprocessServerTests::test_sigterm_closes_pool (socket file missing)
- test_codesrv_nav.py::SubprocessServerTests::test_sigkill_leaves_no_language_server (socket file missing)
- test_codesrv_nav.py::SubprocessServerTests::test_idle_exit_leaves_no_language_server (socket file missing)
- test_local_nav_route.py::NavRoute::test_usage_log_nav_op
- test_local_nav_route.py::NavRoute::test_timeout_falls_back_without_kill
- test_local_nav_route.py::NavRoute::test_fallback_flag_runs_script_without_server_output
- test_local_nav_route.py::NavRoute::test_bad_json_and_closed
- test_local_nav_route.py::NavRoute::test_server_answers (3 SUBFAILED subtests, codes 0/2/3)
- test_local_paths.py::HelperTests::test_srv_connect_ok

cwd-caused failures (10, same as the after-phase-2 baseline, identical in all three runs; the message is `orch <verb>: cwd is a job worktree; run it from the main checkout`):

- test_orch_name.py::OrchNameTest::test_all_phases_done_exits_with_message
- test_orch_name.py::OrchNameTest::test_no_name_and_no_stage_exits_with_message
- test_orch_name.py::OrchNameTest::test_old_stage_option_with_phase_path_still_works
- test_orch_name.py::OrchNameTest::test_phase_path_as_name_still_works
- test_orch_name.py::OrchNameTest::test_retry_name_writes_to_open_phase
- test_orch_name.py::OrchNameTest::test_skip_name_writes_to_open_phase
- test_lead_returns.py::LeadReturns::test_post_publish_ops_failures_are_warnings
- test_retry_pick_conflict.py::RetryPickConflictTest::test_printed_retry_line_parses
- test_skip_timed_out.py::SkipViaMainTest::test_main_skip_without_note_is_refused
- test_skip_timed_out.py::SkipViaMainTest::test_next_does_not_redispatch_a_noted_timed_out_skip

No order-dependence failures observed.
