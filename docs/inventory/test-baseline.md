# Test suite baseline (unchanged tree)

Measured before task-1 of stage test-pass/phases/01-isolation-known-fixes changed anything. Worktree: job worktree of task-1 (branch job/test-pass/phases/01-isolation-known-fixes-task-1), cwd outside the main checkout.

## Test count

Command: `scripts/dev.sh pytest --collect-only -q -p no:cacheprovider .claude/tools/tests`

Result: 5941 tests collected in 660 files.

## Wall time of scripts/dev.sh test

Command: `scripts/dev.sh test` (ptest, parallel, one file per process).

Result: 99.0 s reported by ptest (about 101 s wall by `date +%s`). Exit 1: 5 files red (test_orch.py, test_retry_pick_conflict.py, test_lead_returns.py, test_orch_name.py, test_skip_timed_out.py), 11 tests skipped. Cause of the red: the job worktree is not the main checkout, and these tests expect the main checkout cwd (`orch ... cwd is a job worktree`). Environment, not suite content.

## Wall time of scripts/dev.sh cov

Command: `scripts/dev.sh cov` (ptest --cov, parallel, one file per process), run via `cs-qrun -- scripts/dev.sh cov` as a background process with `Date.now()` timestamps around it.

Result: 104.2 s reported by ptest (113.3 s wall by `Date.now()`), 659 files, 11 tests skipped. Exit 1: the same 5 files red as `scripts/dev.sh test` (test_orch.py, test_retry_pick_conflict.py, test_lead_returns.py, test_orch_name.py, test_skip_timed_out.py). Same cause as the test run: the job worktree is not the main checkout and these tests expect the main checkout cwd. Environment, not suite content.

## Slowest 100 tests

Command: `scripts/dev.sh pytest -q -p no:cacheprovider --durations=0 -rs .claude/tools/tests` (durations=0 lists all; top 100 taken). Serial run: summary line not in the log (broken pipe at end); the pipe cut only the trailing summary after the descending durations list, so these top 100 rows are complete, while per-file totals in the next section sum only printed lines and are a lower bound.

| Time | Phase | Test |
|---|---|---|
| 15.06s | call | `.claude/tools/tests/test_lsp_offline.py::ReusedClientTests::test_diag_after_edit_reports_fresh_result` |
| 5.36s | call | `.claude/tools/tests/test_ptest_mutant_red.py::PtestMutantRedTest::test_same_size_same_second_mutant_is_red` |
| 5.35s | call | `.claude/tools/tests/test_agent_files.py::Categories::test_why_lines_are_grouped_by_category` |
| 5.07s | call | `.claude/tools/tests/test_codesrv_nav.py::SubprocessServerTests::test_idle_exit_leaves_no_language_server` |
| 4.05s | call | `.claude/tools/tests/test_lsp.py::DiagTest::test_rust_error_found` |
| 3.80s | call | `.claude/tools/tests/test_repo_null.py::RepoNullTest::test_code_context_repo_null_passes_workspace` |
| 3.69s | call | `.claude/tools/tests/test_sync_compare.py::SyncCompareTests::test_changed_tool_file_in_home_does_not_block` |
| 3.23s | call | `.claude/tools/tests/test_sync_compare.py::SyncCompareTests::test_code_on_stage_branch_is_compared_to_master_not_blocking` |
| 2.73s | call | `.claude/tools/tests/test_ptest_mutant_red.py::PtestMutantRedTest::test_intact_module_is_green` |
| 2.72s | call | `.claude/tools/tests/test_plan_context_phase.py::PhaseContext::test_explore_mode_names_files` |
| 2.68s | call | `.claude/tools/tests/test_ptest_nomatch.py::NoMatchTest::test_pattern_with_a_file_passes` |
| 2.68s | call | `.claude/tools/tests/test_ptest_mutant_red.py::PtestMutantRedTest::test_mutated_module_is_red` |
| 2.65s | call | `.claude/tools/tests/test_tmp_leak.py::TmpLeakTest::test_sample_of_suite_leaves_nothing` |
| 2.65s | call | `.claude/tools/tests/test_ptest_nomatch.py::ImportTreeTest::test_pristine_tree_passes` |
| 2.50s | call | `.claude/tools/tests/test_sync_compare.py::SyncCompareTests::test_practice_on_stage_branch_still_blocks` |
| 2.50s | call | `.claude/tools/tests/test_ptest.py::PtestTest::test_cov_xml_writes_the_file` |
| 2.49s | call | `.claude/tools/tests/test_branch_leak.py::NoGitScenarioKeepsRealCheckout::test_feature_driver_inside_checkout_leaves_branch_state` |
| 2.15s | call | `.claude/tools/tests/test_sync_compare.py::SyncCompareTests::test_agent_on_stage_branch_still_blocks` |
| 2.13s | call | `.claude/tools/tests/test_sync_compare.py::SyncCompareTests::test_changed_agent_body_in_home_exits_10` |
| 2.11s | call | `.claude/tools/tests/test_sync_compare.py::SyncCompareTests::test_apply_then_compare_exits_0_and_lists_no_agent` |
| 2.09s | call | `.claude/tools/tests/test_qrun_postgres.py::PostgresFlagTest::test_instance_removed_when_command_times_out` |
| 2.08s | call | `.claude/tools/tests/test_qrun_postgres.py::PostgresFlagTest::test_start_and_run_share_one_deadline` |
| 2.08s | call | `.claude/tools/tests/test_qrun.py::T::test_timeout_kills_a_reparented_grandchild` |
| 2.02s | call | `.claude/tools/tests/test_driver_script.py::RunScriptTest::test_timeout_kills_grandchildren_too` |
| 2.00s | call | `.claude/tools/tests/test_progress.py::RunWaveEvents::test_event_prints_while_do_wave_still_runs_and_each_line_once` |
| 1.82s | call | `.claude/tools/tests/test_cmdindex.py::TestWrappers::test_each_container_wrapper_runs_target` |
| 1.45s | call | `.claude/tools/tests/test_gate_cov_exit.py::GateCovExitTest::test_cov_exits_non_zero_on_failing_test` |
| 1.28s | call | `.claude/tools/tests/test_claude_md_sync.py::ClaudeMdSync::test_installed_claude_md_matches_source` |
| 1.10s | call | `.claude/tools/tests/test_gates_parallel.py::ParallelGates::test_failing_gate_in_group_fails_and_later_still_runs` |
| 1.08s | call | `.claude/tools/tests/test_localq.py::T::test_unopenable_count_is_per_pass_so_busy_slot_still_waits` |
| 1.05s | call | `.claude/tools/tests/test_qrun_ptest.py::TestGateTimeout::test_short_limit_wins_and_a_backgrounded_wait_counts` |
| 1.05s | call | `.claude/tools/tests/test_qrun_postgres.py::PostgresFlagTest::test_start_timeout_kills_child_and_removes_instance` |
| 1.04s | call | `.claude/tools/tests/test_configuration_facade_guard.py::ConfigurationFacadeGuardTest::test_importers_resolve` |
| 1.03s | call | `.claude/tools/tests/test_lsp_pool.py::FailureTests::test_silent_server_retries_once_then_fallback` |
| 1.01s | call | `.claude/tools/tests/test_safeshell.py::Check::test_run` |
| 1.00s | call | `.claude/tools/tests/test_provider_vibe.py::VibeTests::test_a_run_past_the_time_cap_is_stopped_and_reruns_on_claude` |
| 1.00s | call | `.claude/tools/tests/test_lsp_offline.py::RobustnessTests::test_silent_server_hits_request_deadline` |
| 0.94s | call | `.claude/tools/tests/test_final_check.py::FinalFixRoute::test_fixed_suite_moves_on_and_a_red_browser_check_gets_its_own_round` |
| 0.91s | call | `.claude/tools/tests/test_lsp_pool.py::ConcurrencyTests::test_same_key_serialises` |
| 0.82s | call | `.claude/tools/tests/test_max_tasks.py::PlanCheckLimit::test_31_tasks_fail_30_pass_and_the_limit_is_configurable` |
| 0.75s | call | `.claude/tools/tests/test_split_snapshots.py::SplitSnapshotTest::test_dry_run_steps_per_case` |
| 0.72s | call | `.claude/tools/tests/test_gate_slots.py::TestHeld::test_nineteen_runners_three_slots_peak_is_three` |
| 0.69s | call | `.claude/tools/tests/test_localq.py::T::test_timeout_when_all_busy` |
| 0.63s | call | `.claude/tools/tests/test_provider_vibe.py::VibeTests::test_concurrency_capped_by_max_parallel` |
| 0.63s | call | `.claude/tools/tests/test_install_claude_config.py::InstallClaudeConfigTest::test_updated_file_reaches_the_vm_and_old_copy_is_kept` |
| 0.60s | call | `.claude/tools/tests/test_lsp.py::PollTests::test_gives_up_at_deadline` |
| 0.60s | call | `.claude/tools/tests/test_localq.py::T::test_at_most_n_run_at_once_and_all_finish` |
| 0.60s | call | `.claude/tools/tests/test_claude_run.py::RunClaudeTest::test_a_report_without_a_verdict_does_not_close_the_session` |
| 0.59s | call | `.claude/tools/tests/test_subprocess_env_home.py::SubprocessEnvHomeTest::test_no_new_offender` |
| 0.59s | call | `.claude/tools/tests/test_subprocess_env_home.py::SubprocessEnvHomeTest::test_baseline_only_shrinks` |
| 0.57s | call | `.claude/tools/tests/test_lead_returns.py::LeadReturns::test_post_publish_ops_failures_are_warnings` |
| 0.51s | call | `.claude/tools/tests/test_ux_run.py::UxRunTest::test_build_timeout_is_a_fail_verdict` |
| 0.51s | call | `.claude/tools/tests/test_install_claude_config.py::InstallClaudeConfigTest::test_new_file_in_the_checkout_is_copied` |
| 0.51s | call | `.claude/tools/tests/test_install_claude_config.py::InstallClaudeConfigTest::test_local_edit_of_a_managed_file_is_replaced_but_saved` |
| 0.51s | call | `.claude/tools/tests/test_gates_final.py::WhereTheyRunTest::test_not_in_task_gates_not_at_the_merge_gate_once_in_the_final_test` |
| 0.50s | call | `.claude/tools/tests/test_lsp.py::PollTests::test_returns_early_when_enough` |
| 0.47s | call | `.claude/tools/tests/test_install_claude_config.py::InstallClaudeConfigTest::test_a_replaced_bin_file_is_saved_by_copy_and_never_moved_away` |
| 0.42s | call | `.claude/tools/tests/test_install_claude_config.py::InstallClaudeConfigTest::test_dry_run_with_a_missing_local_bin_link_does_not_claim_up_to_date` |
| 0.41s | call | `.claude/tools/tests/test_repo_gate_hits.py::RepoIsCleanTest::test_no_empty_test_in_this_repo` |
| 0.40s | call | `.claude/tools/tests/test_local_nav_route.py::NavRoute::test_timeout_falls_back_without_kill` |
| 0.40s | call | `.claude/tools/tests/test_install_claude_config.py::InstallClaudeConfigTest::test_dry_run_lists_overwrites_and_leaves_home_byte_identical` |
| 0.38s | call | `.claude/tools/tests/test_merge_wave.py::MergeWaveTest::test_the_merge_gates_are_logged_per_command` |
| 0.33s | call | `.claude/tools/tests/test_session_routing.py::ClaudeSessionIsClaudeOnly::test_only_the_composition_root_imports_the_routed_session` |
| 0.33s | call | `.claude/tools/tests/test_qrun.py::T::test_cargo_real` |
| 0.33s | call | `.claude/tools/tests/test_lsp.py::DiagTest::test_error_found` |
| 0.33s | call | `.claude/tools/tests/test_install_claude_config.py::InstallClaudeConfigTest::test_rerun_without_changes_is_skipped` |
| 0.33s | call | `.claude/tools/tests/test_gate_hygiene.py::TestScanDiff::test_fake_key_in_changed_file_is_a_finding` |
| 0.32s | call | `.claude/tools/tests/test_ptest_mutant_red.py::PtestMutantRedTest::test_coverage_run_is_green` |
| 0.32s | call | `.claude/tools/tests/test_install_claude_config.py::InstallClaudeConfigTest::test_vm_only_files_stay_and_pycache_is_ignored` |
| 0.32s | call | `.claude/tools/tests/test_gate_hygiene.py::TestScanDiff::test_unchanged_file_with_key_is_not_scanned` |
| 0.32s | call | `.claude/tools/tests/test_gate_hygiene.py::TestScanDiff::test_clean_changed_file_is_no_finding` |
| 0.32s | call | `.claude/tools/tests/test_explore_context_partial.py::ExploreContextTest::test_finished_loop_has_no_partial_label` |
| 0.31s | call | `.claude/tools/tests/test_merge_wave.py::MergeWaveTest::test_red_tests_remove_merged_branches_and_rerun_is_idempotent` |
| 0.30s | call | `.claude/tools/tests/test_gates_parallel.py::ParallelGates::test_serial_without_groups` |
| 0.30s | call | `.claude/tools/tests/test_gate_hygiene.py::TestScanDiff::test_temp_copy_is_removed` |
| 0.30s | call | `.claude/tools/tests/test_claude_run.py::RunClaudeTest::test_a_session_over_the_timeout_is_killed` |
| 0.30s | call | `.claude/tools/tests/test_claude_run.py::RunClaudeTest::test_a_hung_session_is_closed_after_its_report_has_a_verdict` |
| 0.28s | call | `.claude/tools/tests/test_pr_poll_log.py::StatusRollupOnlyInSweep::test_no_gh_field_list_names_statusCheckRollup_outside_sweep` |
| 0.28s | call | `.claude/tools/tests/test_max_tasks.py::PlanCheckLimit::test_started_tasks_do_not_count` |
| 0.27s | call | `.claude/tools/tests/test_explore_context_partial.py::ExploreContextTest::test_cut_off_loop_is_labelled_partial` |
| 0.26s | call | `.claude/tools/tests/test_wave.py::WaveTest::test_live_lock_means_no_review_recover` |
| 0.26s | call | `.claude/tools/tests/test_wave.py::WaveTest::test_live_lock_blocks_the_run` |
| 0.26s | call | `.claude/tools/tests/test_wave.py::WaveTest::test_checkout_lock_of_another_stage_blocks_the_run` |
| 0.26s | call | `.claude/tools/tests/test_merge_wave.py::MergeWaveTest::test_gate_warn_ok_refuses_plain_failure_star_and_bad_exit` |
| 0.26s | call | `.claude/tools/tests/test_gates_merge.py::WhereTheyRunTest::test_zero_runs_in_task_gates_one_run_at_the_merge_gate` |
| 0.26s | call | `.claude/tools/tests/test_feature.py::FeatureDriver::test_live_feature_lock_refuses_a_second_driver` |
| 0.25s | call | `.claude/tools/tests/test_wave.py::WaveTest::test_takeover_by_four_drivers_gives_one_winner` |
| 0.25s | call | `.claude/tools/tests/test_wave.py::WaveTest::test_lock_is_taken_once_and_leaves_no_temp_files` |
| 0.25s | call | `.claude/tools/tests/test_merge_wave.py::MergeWaveTest::test_done_merges_tests_and_removes` |
| 0.24s | call | `.claude/tools/tests/test_merge_wave.py::MergeWaveTest::test_task_without_a_job_worktree_is_nothing_to_merge` |
| 0.24s | call | `.claude/tools/tests/test_final_check.py::FinalCheckTest::test_run_all_runs_everything_and_report_puts_failures_first` |
| 0.23s | call | `.claude/tools/tests/test_orch_phases_d.py::PhaseTest::test_retro_signals_and_done_message` |
| 0.23s | call | `.claude/tools/tests/test_gates.py::GateRunTest::test_all_gates_run_and_report_names_every_red` |
| 0.22s | call | `.claude/tools/tests/test_merge_wave.py::MergeWaveTest::test_stale_job_branch_is_rebased_before_merge` |
| 0.22s | call | `.claude/tools/tests/test_merge_wave.py::MergeWaveTest::test_each_groups_reach_run_all` |
| 0.22s | call | `.claude/tools/tests/test_install_claude_config.py::InstallClaudeConfigTest::test_failing_rsync_on_a_populated_home_is_not_reported_as_done` |
| 0.22s | call | `.claude/tools/tests/test_import_cycles.py::ImportCycleTest::test_no_cycles` |
| 0.22s | call | `.claude/tools/tests/test_extra_tools_cli.py::Run::test_run_real_subprocess_with_stub_and_errors` |
| 0.21s | call | `.claude/tools/tests/test_orch_phases_d.py::PhaseTest::test_second_ux_fixes_goes_to_main` |
| 0.21s | call | `.claude/tools/tests/test_orch_phases_a.py::PhaseTest::test_audit_fixes_are_planned_by_sub_architect_and_run_as_normal_tasks` |

## Duration totals by test file (top 40)

Command: `scripts/dev.sh pytest -q -p no:cacheprovider --durations=0 -rs .claude/tools/tests` (the same serial run as "Slowest 100 tests"); all phases summed per file from its `--durations=0` output. The run's log was cut by a broken pipe at the end, so totals sum only the printed lines and are a lower bound per file.

| Seconds | File |
|---|---|
| 16.48 | `.claude/tools/tests/test_lsp_offline.py` |
| 15.81 | `.claude/tools/tests/test_sync_compare.py` |
| 11.09 | `.claude/tools/tests/test_ptest_mutant_red.py` |
| 6.02 | `.claude/tools/tests/test_lsp.py` |
| 5.64 | `.claude/tools/tests/test_codesrv_nav.py` |
| 5.50 | `.claude/tools/tests/test_qrun_postgres.py` |
| 5.38 | `.claude/tools/tests/test_ptest_nomatch.py` |
| 5.35 | `.claude/tools/tests/test_agent_files.py` |
| 4.34 | `.claude/tools/tests/test_ptest.py` |
| 3.82 | `.claude/tools/tests/test_install_claude_config.py` |
| 3.81 | `.claude/tools/tests/test_repo_null.py` |
| 3.57 | `.claude/tools/tests/test_qrun.py` |
| 3.37 | `.claude/tools/tests/test_merge_wave.py` |
| 3.03 | `.claude/tools/tests/test_plan_context_phase.py` |
| 2.71 | `.claude/tools/tests/test_tmp_leak.py` |
| 2.49 | `.claude/tools/tests/test_branch_leak.py` |
| 2.41 | `.claude/tools/tests/test_release_steps.py` |
| 2.41 | `.claude/tools/tests/test_wt.py` |
| 2.37 | `.claude/tools/tests/test_localq.py` |
| 2.19 | `.claude/tools/tests/test_wave.py` |
| 2.19 | `.claude/tools/tests/test_lsp_pool.py` |
| 2.05 | `.claude/tools/tests/test_provider_vibe.py` |
| 2.02 | `.claude/tools/tests/test_driver_script.py` |
| 2.00 | `.claude/tools/tests/test_progress.py` |
| 1.96 | `.claude/tools/tests/test_cmdindex.py` |
| 1.74 | `.claude/tools/tests/test_final_check.py` |
| 1.70 | `.claude/tools/tests/test_gates_parallel.py` |
| 1.52 | `.claude/tools/tests/test_plan.py` |
| 1.52 | `.claude/tools/tests/test_local_merge.py` |
| 1.50 | `.claude/tools/tests/test_gate_cov_exit.py` |
| 1.37 | `.claude/tools/tests/test_pr_steps.py` |
| 1.31 | `.claude/tools/tests/test_linkguard.py` |
| 1.31 | `.claude/tools/tests/test_gate_hygiene.py` |
| 1.29 | `.claude/tools/tests/test_claude_md_sync.py` |
| 1.23 | `.claude/tools/tests/test_max_tasks.py` |
| 1.23 | `.claude/tools/tests/test_claude_run.py` |
| 1.18 | `.claude/tools/tests/test_subprocess_env_home.py` |
| 1.17 | `.claude/tools/tests/test_orch_phases_c.py` |
| 1.16 | `.claude/tools/tests/test_stage_sequence.py` |
| 1.11 | `.claude/tools/tests/test_localdev.py` |

## Skipped tests with reason (pytest -rs)

Command: `scripts/dev.sh pytest -q -p no:cacheprovider --durations=0 -rs .claude/tools/tests` (the same serial run; `-rs` prints the skip reasons). 14 skip lines. Parallel `scripts/dev.sh test` reported 11 skipped.

| Location | Reason |
|---|---|
| `.claude/tools/tests/integration/test_real_project.py:60` | integration: set PIPELINE_PROJECT_DIR to a project with pipeline.json |
| `.claude/tools/tests/integration/test_real_project.py:45` | integration: set PIPELINE_PROJECT_DIR to a project with pipeline.json |
| `.claude/tools/tests/integration/test_real_project.py:50` | integration: set PIPELINE_PROJECT_DIR to a project with pipeline.json |
| `.claude/tools/tests/test_codesrv_paths.py:173` | timing sensitive: set TIMING_TESTS=1 to run |
| `.claude/tools/tests/test_codesrv_paths.py:150` | timing sensitive: set TIMING_TESTS=1 to run |
| `.claude/tools/tests/test_codesrv_paths.py:164` | timing sensitive: set TIMING_TESTS=1 to run |
| `.claude/tools/tests/test_codesrv_paths.py:191` | timing sensitive: set TIMING_TESTS=1 to run |
| `.claude/tools/tests/test_lsp.py:45` | container only: pyright-langserver not installed or not runnable |
| `.claude/tools/tests/test_servectl.py:166` | timing sensitive: set TIMING_TESTS=1 to run |
| `.claude/tools/tests/test_servectl.py:127` | timing sensitive: set TIMING_TESTS=1 to run |
| `.claude/tools/tests/test_servectl.py:136` | timing sensitive: set TIMING_TESTS=1 to run |
| `.claude/tools/tests/test_servectl.py:117` | timing sensitive: set TIMING_TESTS=1 to run |
| `.claude/tools/tests/test_servectl.py:172` | timing sensitive: set TIMING_TESTS=1 to run |
| `.claude/tools/tests/test_servectl.py:106` | timing sensitive: set TIMING_TESTS=1 to run |
