# Test suite baseline after phases 1-2 (before task-2 to task-6)

Re-measure of the suite after phases 1 and 2 merged. It is the new "before" for stage test-pass/phases/03-speed-ci-score. The older baseline is in docs/inventory/test-baseline.md.

Checkout: job worktree of task-1 (branch job/test-pass/phases/03-speed-ci-score-task-1), cwd outside the main checkout. Unchanged tree: this task edits no production or test file. Decision: the job worktree is the checkout for every number here. The task title says "main checkout numbers, slowest 50"; the Done line says `--durations=60` and does not name a checkout. Lead to align the title. Slowest list here is top 60 per the Done line.

Red: the orch tools (test_orch_name, test_skip_timed_out, test_retry_pick_conflict, test_lead_returns) refuse to run from a job worktree ("cwd is a job worktree; run it from the main checkout"). Serial run: 10 failed tests. ptest run: 4 failed files. These red tests come from the checkout, not from the suite tree; they are named here, not hidden.

## Test count

Command: `scripts/dev.sh pytest --collect-only -q -p no:cacheprovider .claude/tools/tests`

Result: 5906 tests in 656 files, summed from the per-file counts of the collect log. The pytest summary line is not in the log, so this sum is the count to use. The older baseline had 5941 tests in 660 files.

## Skipped count

Command: `scripts/dev.sh pytest -q -p no:cacheprovider -rs --durations=0 .claude/tools/tests` (serial, skip report from `-rs`).

Result: 13 skipped (sum of the `SKIPPED [n]` lines). Serial run also gave 10 failed (the orch tests above). Derived passed count: 5906 - 13 - 10 = 5883, not a reported summary.

Command: `scripts/dev.sh test` (ptest, see below) reported 10 tests skipped. The two counts differ by method (serial `-rs` vs. ptest per-file), so the baseline skipped figure is 10 to 13 depending on method. The older baseline had 11 skipped.

## Wall time of scripts/dev.sh test

Command: `cs-qrun -- scripts/dev.sh test`

Result: 69.4 s (ptest summary line: 655 files, 4 failed, 10 tests skipped). Checkout: job worktree, not the main checkout. Red files: test_lead_returns.py, test_retry_pick_conflict.py, test_skip_timed_out.py, test_orch_name.py (cwd-caused, see above). The older baseline (99.0 s by ptest) had 5 red files from the cwd, so it is not a clean number either.

## Wall time of scripts/dev.sh cov

Command: `cs-qrun -- scripts/dev.sh cov`

Result: 110.6 s (ptest summary line: 655 files, 4 failed, 10 tests skipped). Checkout: job worktree, not the main checkout. Same 4 red files as the test run. The older baseline (104.2 s by ptest) had the same 5 red files.

## Slowest tests (top 60)

Command: `scripts/dev.sh pytest -q -p no:cacheprovider --durations=60 .claude/tools/tests` (serial; the 10 failed tests are in the run, so these durations are from a run with those failures).

| Seconds | Phase | file::test |
|---|---|---|
| 15.07 | call | `.claude/tools/tests/test_lsp_offline.py::ReusedClientTests::test_diag_after_edit_reports_fresh_result` |
| 5.32 | call | `.claude/tools/tests/test_agent_files.py::Categories::test_why_lines_are_grouped_by_category` |
| 5.16 | call | `.claude/tools/tests/test_ptest_mutant_red.py::PtestMutantRedTest::test_same_size_same_second_mutant_is_red` |
| 5.10 | call | `.claude/tools/tests/test_codesrv_nav.py::SubprocessServerTests::test_idle_exit_leaves_no_language_server` |
| 4.90 | call | `.claude/tools/tests/test_repo_null.py::RepoNullTest::test_code_context_repo_null_passes_workspace` |
| 3.74 | call | `.claude/tools/tests/test_sync_compare.py::SyncCompareTests::test_changed_tool_file_in_home_does_not_block` |
| 3.30 | call | `.claude/tools/tests/test_sync_compare.py::SyncCompareTests::test_code_on_stage_branch_is_compared_to_master_not_blocking` |
| 2.84 | call | `.claude/tools/tests/test_tmp_leak.py::TmpLeakTest::test_sample_of_suite_leaves_nothing` |
| 2.68 | call | `.claude/tools/tests/test_plan_context_phase.py::PhaseContext::test_explore_mode_names_files` |
| 2.59 | call | `.claude/tools/tests/test_ptest_nomatch.py::ImportTreeTest::test_pristine_tree_passes` |
| 2.58 | call | `.claude/tools/tests/test_ptest_mutant_red.py::PtestMutantRedTest::test_mutated_module_is_red` |
| 2.55 | call | `.claude/tools/tests/test_ptest_mutant_red.py::PtestMutantRedTest::test_intact_module_is_green` |
| 2.54 | call | `.claude/tools/tests/test_ptest_nomatch.py::NoMatchTest::test_pattern_with_a_file_passes` |
| 2.51 | call | `.claude/tools/tests/test_sync_compare.py::SyncCompareTests::test_practice_on_stage_branch_still_blocks` |
| 2.34 | call | `.claude/tools/tests/test_ptest.py::PtestTest::test_cov_xml_writes_the_file` |
| 2.19 | call | `.claude/tools/tests/test_sync_compare.py::SyncCompareTests::test_agent_on_stage_branch_still_blocks` |
| 2.15 | call | `.claude/tools/tests/test_sync_compare.py::SyncCompareTests::test_apply_then_compare_exits_0_and_lists_no_agent` |
| 2.15 | call | `.claude/tools/tests/test_sync_compare.py::SyncCompareTests::test_changed_agent_body_in_home_exits_10` |
| 2.08 | call | `.claude/tools/tests/test_qrun_postgres.py::PostgresFlagTest::test_instance_removed_when_command_times_out` |
| 2.08 | call | `.claude/tools/tests/test_qrun_postgres.py::PostgresFlagTest::test_start_and_run_share_one_deadline` |
| 2.08 | call | `.claude/tools/tests/test_qrun.py::T::test_timeout_kills_a_reparented_grandchild` |
| 2.01 | call | `.claude/tools/tests/test_lsp.py::DiagTest::test_rust_error_found` |
| 2.00 | call | `.claude/tools/tests/test_driver_script.py::RunScriptTest::test_timeout_kills_grandchildren_too` |
| 2.00 | call | `.claude/tools/tests/test_progress.py::RunWaveEvents::test_event_prints_while_do_wave_still_runs_and_each_line_once` |
| 1.99 | call | `.claude/tools/tests/test_branch_leak.py::NoGitScenarioKeepsRealCheckout::test_feature_driver_inside_checkout_leaves_branch_state` |
| 1.63 | call | `.claude/tools/tests/test_cmdindex.py::TestWrappers::test_each_container_wrapper_runs_target` |
| 1.49 | call | `.claude/tools/tests/test_localq.py::T::test_unopenable_count_is_per_pass_so_busy_slot_still_waits` |
| 1.25 | call | `.claude/tools/tests/test_claude_md_sync.py::ClaudeMdSync::test_installed_claude_md_matches_source` |
| 1.24 | call | `.claude/tools/tests/test_gate_cov_exit.py::GateCovExitTest::test_cov_exits_non_zero_on_failing_test` |
| 1.10 | call | `.claude/tools/tests/test_gates_parallel.py::ParallelGates::test_failing_gate_in_group_fails_and_later_still_runs` |
| 1.05 | call | `.claude/tools/tests/test_qrun_postgres.py::PostgresFlagTest::test_start_timeout_kills_child_and_removes_instance` |
| 1.04 | call | `.claude/tools/tests/test_qrun_ptest.py::TestGateTimeout::test_short_limit_wins_and_a_backgrounded_wait_counts` |
| 1.02 | call | `.claude/tools/tests/test_lsp_pool.py::FailureTests::test_silent_server_retries_once_then_fallback` |
| 1.01 | call | `.claude/tools/tests/test_safeshell.py::Check::test_run` |
| 1.00 | call | `.claude/tools/tests/test_provider_vibe.py::VibeTests::test_a_run_past_the_time_cap_is_stopped_and_reruns_on_claude` |
| 1.00 | call | `.claude/tools/tests/test_lsp_offline.py::RobustnessTests::test_silent_server_hits_request_deadline` |
| 0.92 | call | `.claude/tools/tests/test_lsp_pool.py::ConcurrencyTests::test_same_key_serialises` |
| 0.83 | call | `.claude/tools/tests/test_localq.py::T::test_timeout_when_all_busy` |
| 0.80 | call | `.claude/tools/tests/test_configuration_facade_guard.py::ConfigurationFacadeGuardTest::test_importers_resolve` |
| 0.78 | call | `.claude/tools/tests/test_final_check.py::FinalFixRoute::test_fixed_suite_moves_on_and_a_red_browser_check_gets_its_own_round` |
| 0.77 | call | `.claude/tools/tests/test_split_snapshots.py::SplitSnapshotTest::test_dry_run_steps_per_case` |
| 0.72 | call | `.claude/tools/tests/test_max_tasks.py::PlanCheckLimit::test_31_tasks_fail_30_pass_and_the_limit_is_configurable` |
| 0.64 | call | `.claude/tools/tests/test_provider_vibe.py::VibeTests::test_concurrency_capped_by_max_parallel` |
| 0.60 | call | `.claude/tools/tests/test_claude_run.py::RunClaudeTest::test_a_report_without_a_verdict_does_not_close_the_session` |
| 0.60 | call | `.claude/tools/tests/test_lsp.py::PollTests::test_gives_up_at_deadline` |
| 0.59 | call | `.claude/tools/tests/test_lead_returns.py::LeadReturns::test_post_publish_ops_failures_are_warnings` |
| 0.56 | call | `.claude/tools/tests/test_subprocess_env_home.py::SubprocessEnvHomeTest::test_baseline_only_shrinks` |
| 0.55 | call | `.claude/tools/tests/test_gate_slots.py::TestHeld::test_nineteen_runners_three_slots_peak_is_three` |
| 0.55 | call | `.claude/tools/tests/test_suite_hygiene.py::SuiteHygieneTest::test_tree_has_no_offenders` |
| 0.52 | call | `.claude/tools/tests/test_subprocess_env_home.py::SubprocessEnvHomeTest::test_no_new_offender` |
| 0.51 | call | `.claude/tools/tests/test_ux_run.py::UxRunTest::test_build_timeout_is_a_fail_verdict` |
| 0.50 | call | `.claude/tools/tests/test_lsp.py::PollTests::test_returns_early_when_enough` |
| 0.41 | call | `.claude/tools/tests/test_gates_final.py::WhereTheyRunTest::test_not_in_task_gates_not_at_the_merge_gate_once_in_the_final_test` |
| 0.40 | call | `.claude/tools/tests/test_local_nav_route.py::NavRoute::test_timeout_falls_back_without_kill` |
| 0.36 | call | `.claude/tools/tests/test_repo_gate_hits.py::RepoIsCleanTest::test_no_empty_test_in_this_repo` |
| 0.35 | call | `.claude/tools/tests/test_localq.py::T::test_at_most_n_run_at_once_and_all_finish` |
| 0.32 | call | `.claude/tools/tests/test_install_claude_config.py::InstallClaudeConfigTest::test_updated_file_reaches_the_vm_and_old_copy_is_kept` |
| 0.31 | call | `.claude/tools/tests/test_session_routing.py::ClaudeSessionIsClaudeOnly::test_only_the_composition_root_imports_the_routed_session` |
| 0.30 | call | `.claude/tools/tests/test_gates_parallel.py::ParallelGates::test_serial_without_groups` |
| 0.30 | call | `.claude/tools/tests/test_claude_run.py::RunClaudeTest::test_a_session_over_the_timeout_is_killed` |

Note: pytest hides durations under 0.005 s, so the list ends at 0.30 s.

## Duration totals by test file

Command: `scripts/dev.sh pytest -q -p no:cacheprovider -rs --durations=0 .claude/tools/tests` (serial, all durations).

Totals are the sum of the call, setup and teardown durations pytest printed per file. Entries under 0.005 s are hidden by pytest, so each total is a lower bound. 362 files had printed durations; the sum over them is 177.42 s.

| Total (s) | Entries | File |
|---|---|---|
| 16.43 | 22 | `.claude/tools/tests/test_lsp_offline.py` |
| 16.26 | 6 | `.claude/tools/tests/test_sync_compare.py` |
| 10.31 | 3 | `.claude/tools/tests/test_ptest_mutant_red.py` |
| 5.61 | 7 | `.claude/tools/tests/test_codesrv_nav.py` |
| 5.50 | 9 | `.claude/tools/tests/test_qrun_postgres.py` |
| 5.32 | 1 | `.claude/tools/tests/test_agent_files.py` |
| 5.20 | 3 | `.claude/tools/tests/test_ptest_nomatch.py` |
| 4.20 | 14 | `.claude/tools/tests/test_ptest.py` |
| 3.53 | 12 | `.claude/tools/tests/test_lsp.py` |
| 3.26 | 2 | `.claude/tools/tests/test_repo_null.py` |
| 3.15 | 22 | `.claude/tools/tests/test_qrun.py` |
| 3.01 | 12 | `.claude/tools/tests/test_plan_context_phase.py` |
| 2.87 | 18 | `.claude/tools/tests/test_merge_wave.py` |
| 2.79 | 3 | `.claude/tools/tests/test_tmp_leak.py` |
| 2.65 | 90 | `.claude/tools/tests/test_release_steps.py` |
| 2.41 | 51 | `.claude/tools/tests/test_wt.py` |
| 2.33 | 3 | `.claude/tools/tests/test_localq.py` |
| 2.19 | 24 | `.claude/tools/tests/test_wave.py` |
| 2.19 | 13 | `.claude/tools/tests/test_lsp_pool.py` |
| 2.02 | 1 | `.claude/tools/tests/test_branch_leak.py` |
| 2.02 | 26 | `.claude/tools/tests/test_provider_vibe.py` |
| 2.00 | 1 | `.claude/tools/tests/test_driver_script.py` |
| 2.00 | 1 | `.claude/tools/tests/test_progress.py` |
| 1.93 | 10 | `.claude/tools/tests/test_install_claude_config.py` |
| 1.72 | 4 | `.claude/tools/tests/test_gates_parallel.py` |
| 1.67 | 6 | `.claude/tools/tests/test_cmdindex.py` |
| 1.35 | 21 | `.claude/tools/tests/test_local_merge.py` |
| 1.31 | 32 | `.claude/tools/tests/test_plan.py` |
| 1.31 | 8 | `.claude/tools/tests/test_final_check.py` |
| 1.26 | 2 | `.claude/tools/tests/test_claude_md_sync.py` |
| 1.25 | 4 | `.claude/tools/tests/test_gate_cov_exit.py` |
| 1.23 | 6 | `.claude/tools/tests/test_claude_run.py` |
| 1.16 | 21 | `.claude/tools/tests/test_pr_steps.py` |
| 1.15 | 7 | `.claude/tools/tests/test_max_tasks.py` |
| 1.13 | 10 | `.claude/tools/tests/test_stage_sequence.py` |
| 1.09 | 2 | `.claude/tools/tests/test_subprocess_env_home.py` |
| 1.07 | 8 | `.claude/tools/tests/test_gate_hygiene.py` |
| 1.04 | 22 | `.claude/tools/tests/test_linkguard.py` |
| 1.04 | 1 | `.claude/tools/tests/test_qrun_ptest.py` |
| 1.02 | 25 | `.claude/tools/tests/test_release_branch.py` |
| 1.01 | 1 | `.claude/tools/tests/test_safeshell.py` |
| 0.91 | 9 | `.claude/tools/tests/test_orch_phases_c.py` |
| 0.87 | 48 | `.claude/tools/tests/test_orch.py` |
| 0.87 | 8 | `.claude/tools/tests/test_orch_phases_d.py` |
| 0.85 | 5 | `.claude/tools/tests/test_ptest_branch_guard.py` |
| 0.84 | 30 | `.claude/tools/tests/test_localdev.py` |
| 0.80 | 21 | `.claude/tools/tests/test_feature.py` |
| 0.80 | 1 | `.claude/tools/tests/test_configuration_facade_guard.py` |
| 0.80 | 8 | `.claude/tools/tests/test_orch_phases_b.py` |
| 0.79 | 2 | `.claude/tools/tests/test_split_snapshots.py` |
| 0.78 | 12 | `.claude/tools/tests/test_orch_phases_a.py` |
| 0.78 | 10 | `.claude/tools/tests/test_gates_merge.py` |
| 0.77 | 9 | `.claude/tools/tests/test_retry_pick_conflict.py` |
| 0.75 | 46 | `.claude/tools/tests/test_prepare_repo.py` |
| 0.75 | 4 | `.claude/tools/tests/test_lead_returns.py` |
| 0.70 | 16 | `.claude/tools/tests/test_red_base_preflight.py` |
| 0.68 | 9 | `.claude/tools/tests/test_gates_final.py` |
| 0.63 | 40 | `.claude/tools/tests/test_pipeline_steps_graph.py` |
| 0.59 | 13 | `.claude/tools/tests/test_review_guard.py` |
| 0.57 | 6 | `.claude/tools/tests/test_explore_context_partial.py` |
| 0.56 | 16 | `.claude/tools/tests/test_acceptance.py` |
| 0.56 | 1 | `.claude/tools/tests/test_gate_slots.py` |
| 0.54 | 1 | `.claude/tools/tests/test_suite_hygiene.py` |
| 0.54 | 4 | `.claude/tools/tests/test_ux_run.py` |
| 0.52 | 12 | `.claude/tools/tests/test_plan_insert.py` |
| 0.47 | 2 | `.claude/tools/tests/test_local_nav_route.py` |
| 0.45 | 8 | `.claude/tools/tests/test_nested_stage_branch.py` |
| 0.44 | 14 | `.claude/tools/tests/test_write_guard.py` |
| 0.44 | 5 | `.claude/tools/tests/test_run_capture.py` |
| 0.44 | 7 | `.claude/tools/tests/test_retry_refresh.py` |
| 0.43 | 10 | `.claude/tools/tests/test_feature_retro.py` |
| 0.43 | 6 | `.claude/tools/tests/test_sync_prune.py` |
| 0.40 | 12 | `.claude/tools/tests/test_review_reset.py` |
| 0.40 | 13 | `.claude/tools/tests/test_maincheck.py` |
| 0.40 | 11 | `.claude/tools/tests/test_lsp_sync.py` |
| 0.40 | 2 | `.claude/tools/tests/test_import_cycles.py` |
| 0.40 | 9 | `.claude/tools/tests/test_cleanup_branches.py` |
| 0.39 | 38 | `.claude/tools/tests/test_task_gates.py` |
| 0.39 | 39 | `.claude/tools/tests/test_graph_merge_units.py` |
| 0.37 | 10 | `.claude/tools/tests/test_plan_check_stage.py` |
| 0.37 | 7 | `.claude/tools/tests/test_cleanup.py` |
| 0.36 | 5 | `.claude/tools/tests/test_retry_pick.py` |
| 0.35 | 1 | `.claude/tools/tests/test_repo_gate_hits.py` |
| 0.34 | 25 | `.claude/tools/tests/test_testrun.py` |
| 0.33 | 9 | `.claude/tools/tests/test_gates.py` |
| 0.33 | 6 | `.claude/tools/tests/test_worktree_merge_partial.py` |
| 0.33 | 7 | `.claude/tools/tests/test_maincheck_writer.py` |
| 0.32 | 1 | `.claude/tools/tests/test_session_routing.py` |
| 0.32 | 12 | `.claude/tools/tests/test_qrun_fakes.py` |
| 0.31 | 11 | `.claude/tools/tests/test_plan_prereq.py` |
| 0.31 | 16 | `.claude/tools/tests/test_localdev_paths.py` |
| 0.31 | 18 | `.claude/tools/tests/test_ops_steps.py` |
| 0.28 | 11 | `.claude/tools/tests/test_deps_sweep.py` |
| 0.27 | 6 | `.claude/tools/tests/test_wt_git_error.py` |
| 0.27 | 8 | `.claude/tools/tests/test_scopeguard.py` |
| 0.26 | 4 | `.claude/tools/tests/test_plan_task_cap.py` |
| 0.25 | 3 | `.claude/tools/tests/test_retry_rebase_block.py` |
| 0.25 | 9 | `.claude/tools/tests/test_release_notes.py` |
| 0.24 | 9 | `.claude/tools/tests/test_release_generic.py` |
| 0.23 | 2 | `.claude/tools/tests/test_extra_tools_cli.py` |
| 0.23 | 5 | `.claude/tools/tests/test_pr_layouts.py` |
| 0.23 | 6 | `.claude/tools/tests/test_maincheck_revert.py` |
| 0.23 | 12 | `.claude/tools/tests/test_phase_carry.py` |
| 0.22 | 22 | `.claude/tools/tests/test_briefs_rules.py` |
| 0.22 | 3 | `.claude/tools/tests/test_worktree_setup.py` |
| 0.22 | 6 | `.claude/tools/tests/test_vibe_bakeoff.py` |
| 0.22 | 2 | `.claude/tools/tests/test_pr_poll_log.py` |
| 0.21 | 8 | `.claude/tools/tests/test_run_tokens.py` |
| 0.20 | 10 | `.claude/tools/tests/test_work_branch_lifecycle.py` |
| 0.20 | 5 | `.claude/tools/tests/test_master_merged_local.py` |
| 0.20 | 9 | `.claude/tools/tests/test_plan_batch.py` |
| 0.20 | 7 | `.claude/tools/tests/test_plan_depends_line.py` |
| 0.19 | 10 | `.claude/tools/tests/test_sync_script.py` |
| 0.19 | 4 | `.claude/tools/tests/test_ab_caveman.py` |
| 0.18 | 4 | `.claude/tools/tests/test_scans.py` |
| 0.18 | 5 | `.claude/tools/tests/test_skip_job_branch.py` |
| 0.18 | 6 | `.claude/tools/tests/test_retry_addendum.py` |
| 0.17 | 10 | `.claude/tools/tests/test_sec_audit_gate.py` |
| 0.17 | 5 | `.claude/tools/tests/test_merge_fix_ancestor.py` |
| 0.17 | 2 | `.claude/tools/tests/test_retry_conflict_no_dev.py` |
| 0.17 | 3 | `.claude/tools/tests/test_retry_blocked_check.py` |
| 0.17 | 7 | `.claude/tools/tests/test_plan_task_headers.py` |
| 0.17 | 8 | `.claude/tools/tests/test_literals_settings.py` |
| 0.16 | 8 | `.claude/tools/tests/test_plan_problem.py` |
| 0.16 | 2 | `.claude/tools/tests/test_pyproject_entry_points.py` |
| 0.16 | 2 | `.claude/tools/tests/test_retry_conflict.py` |
| 0.16 | 5 | `.claude/tools/tests/test_plan_ui_flag.py` |
| 0.16 | 14 | `.claude/tools/tests/test_configuration_settings_p4.py` |
| 0.16 | 14 | `.claude/tools/tests/test_plan_wiring_orphans.py` |
| 0.15 | 6 | `.claude/tools/tests/test_merge_final_units.py` |
| 0.15 | 7 | `.claude/tools/tests/test_acceptance_timing.py` |
| 0.15 | 10 | `.claude/tools/tests/test_prereview.py` |
| 0.15 | 6 | `.claude/tools/tests/test_plan_carried_notes.py` |
| 0.14 | 3 | `.claude/tools/tests/test_merge_fix_rounds.py` |
| 0.14 | 4 | `.claude/tools/tests/test_worktree_refresh.py` |
| 0.14 | 5 | `.claude/tools/tests/test_driver_mutation_timeout.py` |
| 0.14 | 8 | `.claude/tools/tests/test_audit_context_haiku.py` |
| 0.14 | 5 | `.claude/tools/tests/test_retry_merge_chain.py` |
| 0.14 | 13 | `.claude/tools/tests/test_research_apply.py` |
| 0.14 | 14 | `.claude/tools/tests/test_finaltest_flaky.py` |
| 0.13 | 2 | `.claude/tools/tests/test_review_ccn.py` |
| 0.13 | 3 | `.claude/tools/tests/test_report_tasks.py` |
| 0.13 | 4 | `.claude/tools/tests/test_wave_preflight.py` |
| 0.13 | 4 | `.claude/tools/tests/test_wt_merge_lock.py` |
| 0.13 | 8 | `.claude/tools/tests/test_plan_context_paths.py` |
| 0.13 | 11 | `.claude/tools/tests/test_plan_testcmd.py` |
| 0.13 | 13 | `.claude/tools/tests/test_no_fix_webtest.py` |
| 0.12 | 1 | `.claude/tools/tests/test_retro_numbers_lead.py` |
| 0.12 | 1 | `.claude/tools/tests/test_scratch_isolation.py` |
| 0.12 | 6 | `.claude/tools/tests/test_dev_tools.py` |
| 0.12 | 10 | `.claude/tools/tests/test_audit_context_main.py` |
| 0.12 | 12 | `.claude/tools/tests/test_triggers_signals.py` |
| 0.11 | 5 | `.claude/tools/tests/test_qrun_skips.py` |
| 0.11 | 2 | `.claude/tools/tests/test_main_restore.py` |
| 0.11 | 7 | `.claude/tools/tests/test_pr_ops_branches.py` |
| 0.11 | 10 | `.claude/tools/tests/test_plan_pins.py` |
| 0.11 | 9 | `.claude/tools/tests/test_e1.py` |
| 0.11 | 7 | `.claude/tools/tests/test_gate_record_timing.py` |
| 0.11 | 10 | `.claude/tools/tests/test_tool_probe_plan.py` |
| 0.11 | 11 | `.claude/tools/tests/test_wave_resume_merged_pr.py` |
| 0.11 | 8 | `.claude/tools/tests/test_gate_record.py` |
| 0.10 | 1 | `.claude/tools/tests/test_plan_check_feature_golden.py` |
| 0.10 | 2 | `.claude/tools/tests/test_dev_sh_ccn.py` |
| 0.10 | 4 | `.claude/tools/tests/test_graph_merge_modify_delete.py` |
| 0.10 | 6 | `.claude/tools/tests/test_plan_amend.py` |
| 0.09 | 2 | `.claude/tools/tests/test_wave_run_no_tasks.py` |
| 0.09 | 5 | `.claude/tools/tests/test_worktree_mode.py` |
| 0.09 | 8 | `.claude/tools/tests/test_phase_audit.py` |
| 0.09 | 9 | `.claude/tools/tests/test_audit_run_main.py` |
| 0.09 | 9 | `.claude/tools/tests/test_plan_wiring.py` |
| 0.09 | 9 | `.claude/tools/tests/test_routing_log_dispatch.py` |
| 0.09 | 9 | `.claude/tools/tests/test_research_steps.py` |
| 0.09 | 9 | `.claude/tools/tests/test_entry_aliases.py` |
| 0.09 | 9 | `.claude/tools/tests/test_run_summary.py` |
| 0.09 | 9 | `.claude/tools/tests/test_plan_check_required_checks.py` |
| 0.09 | 6 | `.claude/tools/tests/test_qrun_sweep.py` |
| 0.08 | 2 | `.claude/tools/tests/test_ops_preflight.py` |
| 0.08 | 3 | `.claude/tools/tests/test_release_title_seam.py` |
| 0.08 | 2 | `.claude/tools/tests/test_worktree_refresh_applied.py` |
| 0.08 | 5 | `.claude/tools/tests/test_review_guard_report.py` |
| 0.08 | 4 | `.claude/tools/tests/test_public_words_base.py` |
| 0.08 | 7 | `.claude/tools/tests/test_plan_affected.py` |
| 0.08 | 4 | `.claude/tools/tests/test_acceptance_log.py` |
| 0.08 | 7 | `.claude/tools/tests/test_briefs_docs_rule.py` |
| 0.08 | 6 | `.claude/tools/tests/test_slow_suite.py` |
| 0.08 | 8 | `.claude/tools/tests/test_vibe_guard.py` |
| 0.08 | 8 | `.claude/tools/tests/test_gate_ci_path.py` |
| 0.08 | 8 | `.claude/tools/tests/test_report_path.py` |
| 0.08 | 8 | `.claude/tools/tests/test_servectl.py` |
| 0.08 | 8 | `.claude/tools/tests/test_plan_openapi_pin.py` |
| 0.07 | 2 | `.claude/tools/tests/test_pr_ops_names.py` |
| 0.07 | 2 | `.claude/tools/tests/test_plan_check_worktree_path.py` |
| 0.07 | 2 | `.claude/tools/tests/test_sync_pycache.py` |
| 0.07 | 5 | `.claude/tools/tests/test_qualityrun.py` |
| 0.07 | 6 | `.claude/tools/tests/test_configuration.py` |
| 0.07 | 6 | `.claude/tools/tests/test_retry_sonnet.py` |
| 0.07 | 7 | `.claude/tools/tests/test_public_words_baseline_script.py` |
| 0.07 | 7 | `.claude/tools/tests/test_plan_rules.py` |
| 0.07 | 7 | `.claude/tools/tests/test_plan_ptest_selector.py` |
| 0.07 | 7 | `.claude/tools/tests/test_graph_decide_branches.py` |
| 0.07 | 7 | `.claude/tools/tests/test_env_repair.py` |
| 0.07 | 7 | `.claude/tools/tests/test_dev_gate_brief.py` |
| 0.07 | 7 | `.claude/tools/tests/test_plan_context_haiku.py` |
| 0.07 | 7 | `.claude/tools/tests/test_requests_take.py` |
| 0.07 | 7 | `.claude/tools/tests/test_ci_clean.py` |
| 0.07 | 3 | `.claude/tools/tests/test_sync_caveman.py` |
| 0.07 | 4 | `.claude/tools/tests/test_manual_review.py` |
| 0.06 | 2 | `.claude/tools/tests/test_ledger.py` |
| 0.06 | 3 | `.claude/tools/tests/test_brieflint.py` |
| 0.06 | 5 | `.claude/tools/tests/test_model_guard.py` |
| 0.06 | 6 | `.claude/tools/tests/test_steps_names.py` |
| 0.06 | 6 | `.claude/tools/tests/test_webtest_report_step.py` |
| 0.06 | 6 | `.claude/tools/tests/test_session_cwd.py` |
| 0.06 | 6 | `.claude/tools/tests/test_dev_gate_audit.py` |
| 0.06 | 6 | `.claude/tools/tests/test_report_preflight.py` |
| 0.06 | 6 | `.claude/tools/tests/test_final_test_rerun.py` |
| 0.06 | 6 | `.claude/tools/tests/test_webtest_batches.py` |
| 0.06 | 6 | `.claude/tools/tests/test_plan_review_feature.py` |
| 0.06 | 6 | `.claude/tools/tests/test_claude_flags.py` |
| 0.06 | 6 | `.claude/tools/tests/test_blocked_dev_verify.py` |
| 0.06 | 6 | `.claude/tools/tests/test_routing_log_opus.py` |
| 0.06 | 6 | `.claude/tools/tests/test_audit_remit.py` |
| 0.06 | 6 | `.claude/tools/tests/test_escalation_ladder.py` |
| 0.06 | 1 | `.claude/tools/tests/test_graph_hold_unmerged.py` |
| 0.06 | 1 | `.claude/tools/tests/test_public_words_repo.py` |
| 0.06 | 2 | `.claude/tools/tests/test_wt_commit_noworktree.py` |
| 0.06 | 3 | `.claude/tools/tests/test_plan_gaps.py` |
| 0.06 | 3 | `.claude/tools/tests/test_ux_shots_args.py` |
| 0.05 | 2 | `.claude/tools/tests/test_lp_wiring.py` |
| 0.05 | 3 | `.claude/tools/tests/test_wave_residue.py` |
| 0.05 | 4 | `.claude/tools/tests/test_merge_dedup.py` |
| 0.05 | 5 | `.claude/tools/tests/test_commit.py` |
| 0.05 | 5 | `.claude/tools/tests/test_graph_merge_skip.py` |
| 0.05 | 5 | `.claude/tools/tests/test_verdict_roles.py` |
| 0.05 | 5 | `.claude/tools/tests/test_rework_ladder.py` |
| 0.05 | 5 | `.claude/tools/tests/test_plan_error_review.py` |
| 0.05 | 5 | `.claude/tools/tests/test_ci_drift.py` |
| 0.05 | 5 | `.claude/tools/tests/test_claude_args_dir.py` |
| 0.05 | 5 | `.claude/tools/tests/test_docs_step_modules.py` |
| 0.05 | 5 | `.claude/tools/tests/test_worktrees_bridge.py` |
| 0.05 | 5 | `.claude/tools/tests/test_gate_time_config.py` |
| 0.05 | 5 | `.claude/tools/tests/test_empty_report_recovery.py` |
| 0.05 | 5 | `.claude/tools/tests/test_plan_phase_before.py` |
| 0.04 | 1 | `.claude/tools/tests/test_orch_name.py` |
| 0.04 | 1 | `.claude/tools/tests/test_typing_groups.py` |
| 0.04 | 2 | `.claude/tools/tests/test_plan_context.py` |
| 0.04 | 2 | `.claude/tools/tests/test_plan_edit_affected.py` |
| 0.04 | 3 | `.claude/tools/tests/test_pr_units.py` |
| 0.04 | 2 | `.claude/tools/tests/test_plan_check_docs_free.py` |
| 0.04 | 3 | `.claude/tools/tests/test_wt_commit_exec_bit.py` |
| 0.04 | 4 | `.claude/tools/tests/test_audit_parallel.py` |
| 0.04 | 4 | `.claude/tools/tests/test_stale_findings.py` |
| 0.04 | 4 | `.claude/tools/tests/test_plan_check_git.py` |
| 0.04 | 4 | `.claude/tools/tests/test_privacy_hooks.py` |
| 0.04 | 4 | `.claude/tools/tests/test_depends.py` |
| 0.04 | 4 | `.claude/tools/tests/test_ask_code_query.py` |
| 0.04 | 4 | `.claude/tools/tests/test_plan_testcmd_probe.py` |
| 0.04 | 4 | `.claude/tools/tests/test_audit_cost_caps.py` |
| 0.03 | 1 | `.claude/tools/tests/test_pr_findings_audit.py` |
| 0.03 | 1 | `.claude/tools/tests/test_ptest_home_unchanged.py` |
| 0.03 | 2 | `.claude/tools/tests/test_prereview_fixes.py` |
| 0.03 | 2 | `.claude/tools/tests/test_phase_base.py` |
| 0.03 | 2 | `.claude/tools/tests/test_worktree_manifest.py` |
| 0.03 | 2 | `.claude/tools/tests/test_plan_dryrun.py` |
| 0.03 | 3 | `.claude/tools/tests/test_generated.py` |
| 0.03 | 3 | `.claude/tools/tests/test_audit_run.py` |
| 0.03 | 3 | `.claude/tools/tests/test_audit_suppressions.py` |
| 0.03 | 3 | `.claude/tools/tests/test_extra_review_round.py` |
| 0.03 | 3 | `.claude/tools/tests/test_done_when_manual.py` |
| 0.03 | 3 | `.claude/tools/tests/test_plan_testrun.py` |
| 0.03 | 3 | `.claude/tools/tests/test_guidelines_brief.py` |
| 0.03 | 3 | `.claude/tools/tests/test_audit_ui_e2e.py` |
| 0.03 | 3 | `.claude/tools/tests/test_git_names.py` |
| 0.03 | 3 | `.claude/tools/tests/test_briefs_mutation_rule.py` |
| 0.03 | 3 | `.claude/tools/tests/test_pr_ready_findings.py` |
| 0.03 | 3 | `.claude/tools/tests/test_provider_fallback.py` |
| 0.03 | 3 | `.claude/tools/tests/test_docs_step_links.py` |
| 0.03 | 3 | `.claude/tools/tests/test_orch_report_override.py` |
| 0.03 | 3 | `.claude/tools/tests/test_audit_escalate.py` |
| 0.03 | 3 | `.claude/tools/tests/test_providers_router.py` |
| 0.03 | 3 | `.claude/tools/tests/test_briefs_header.py` |
| 0.03 | 3 | `.claude/tools/tests/test_tool_literals.py` |
| 0.03 | 3 | `.claude/tools/tests/test_reviewer_env.py` |
| 0.03 | 3 | `.claude/tools/tests/test_driver_robustness.py` |
| 0.03 | 3 | `.claude/tools/tests/test_dev_scope_brief.py` |
| 0.03 | 3 | `.claude/tools/tests/test_testrun_maindirt.py` |
| 0.03 | 3 | `.claude/tools/tests/test_registry_files.py` |
| 0.03 | 3 | `.claude/tools/tests/test_plan_lint.py` |
| 0.03 | 3 | `.claude/tools/tests/test_plan_check_publish_recipe.py` |
| 0.03 | 3 | `.claude/tools/tests/test_retro_followups.py` |
| 0.03 | 3 | `.claude/tools/tests/test_dev_sh_sync.py` |
| 0.03 | 3 | `.claude/tools/tests/test_search_shape.py` |
| 0.03 | 3 | `.claude/tools/tests/test_link_private.py` |
| 0.02 | 1 | `.claude/tools/tests/test_remit_split.py` |
| 0.02 | 1 | `.claude/tools/tests/test_vibe_prompt.py` |
| 0.02 | 1 | `.claude/tools/tests/test_ccn_search_units.py` |
| 0.02 | 1 | `.claude/tools/tests/test_image_files.py` |
| 0.02 | 1 | `.claude/tools/tests/test_keep_reason_gate.py` |
| 0.02 | 1 | `.claude/tools/tests/test_brief_shell_rules.py` |
| 0.02 | 1 | `.claude/tools/tests/test_safeshell_characterization.py` |
| 0.02 | 1 | `.claude/tools/tests/test_coverage_env.py` |
| 0.02 | 1 | `.claude/tools/tests/test_limit_probe.py` |
| 0.02 | 2 | `.claude/tools/tests/test_wt_commit_no_index.py` |
| 0.02 | 2 | `.claude/tools/tests/test_webtest_report_brief.py` |
| 0.02 | 2 | `.claude/tools/tests/test_nested_repo_single_source.py` |
| 0.02 | 2 | `.claude/tools/tests/test_skip_timed_out.py` |
| 0.02 | 2 | `.claude/tools/tests/test_graph_reopen_after_cleanup.py` |
| 0.02 | 2 | `.claude/tools/tests/test_gatewatch.py` |
| 0.02 | 2 | `.claude/tools/tests/test_orch_report_replace.py` |
| 0.02 | 2 | `.claude/tools/tests/test_brief_worktree_cwd.py` |
| 0.02 | 2 | `.claude/tools/tests/test_ptest_gitx.py` |
| 0.02 | 2 | `.claude/tools/tests/test_briefs_dbstart.py` |
| 0.02 | 2 | `.claude/tools/tests/test_brief_task_path.py` |
| 0.02 | 2 | `.claude/tools/tests/test_plan_check_preflight.py` |
| 0.02 | 2 | `.claude/tools/tests/test_local_paths.py` |
| 0.02 | 2 | `.claude/tools/tests/test_ptest_merge_only.py` |
| 0.02 | 2 | `.claude/tools/tests/test_split_claude.py` |
| 0.02 | 2 | `.claude/tools/tests/test_plan_marker_select.py` |
| 0.02 | 2 | `.claude/tools/tests/test_starter_tools.py` |
| 0.02 | 2 | `.claude/tools/tests/test_plan_phase_overlap.py` |
| 0.02 | 2 | `.claude/tools/tests/test_host_agents_render.py` |
| 0.02 | 2 | `.claude/tools/tests/test_fix_plan_newest_report.py` |
| 0.01 | 1 | `.claude/tools/tests/test_plan_check_brief_rules.py` |
| 0.01 | 1 | `.claude/tools/tests/test_lp_errors.py` |
| 0.01 | 1 | `.claude/tools/tests/test_plan_ui_e2e.py` |
| 0.01 | 1 | `.claude/tools/tests/test_plan_testcmd_gate_usage.py` |
| 0.01 | 1 | `.claude/tools/tests/test_no_namespace.py` |
| 0.01 | 1 | `.claude/tools/tests/test_cmd_guard.py` |
| 0.01 | 1 | `.claude/tools/tests/test_plan_testline_rules.py` |
| 0.01 | 1 | `.claude/tools/tests/test_plan_ops_inputs.py` |
| 0.01 | 1 | `.claude/tools/tests/test_plan_check_toolcmd.py` |
| 0.01 | 1 | `.claude/tools/tests/test_plan_testcmd_chain.py` |
| 0.01 | 1 | `.claude/tools/tests/test_docfix_step.py` |
| 0.01 | 1 | `.claude/tools/tests/test_no_line_cites.py` |
| 0.01 | 1 | `.claude/tools/tests/test_affected_names.py` |
| 0.01 | 1 | `.claude/tools/tests/test_briefs_headless_grep.py` |
| 0.01 | 1 | `.claude/tools/tests/test_testrun_no_doc_gates.py` |
| 0.01 | 1 | `.claude/tools/tests/test_plan_row_sharing.py` |
| 0.01 | 1 | `.claude/tools/tests/test_retry_prereq_warning.py` |
| 0.01 | 1 | `.claude/tools/tests/test_retry_pick_history.py` |
| 0.01 | 1 | `.claude/tools/tests/test_split_plan_check.py` |
| 0.01 | 1 | `.claude/tools/tests/test_atomic_writes.py` |
| 0.01 | 1 | `.claude/tools/tests/test_claude_signals.py` |
| 0.01 | 1 | `.claude/tools/tests/test_util_state_writes.py` |
| 0.01 | 1 | `.claude/tools/tests/test_audit_freshness.py` |
| 0.01 | 1 | `.claude/tools/tests/test_plan_model_flag.py` |
| 0.01 | 1 | `.claude/tools/tests/test_briefs_tuning.py` |
| 0.01 | 1 | `.claude/tools/tests/test_configuration_facade.py` |
| 0.01 | 1 | `.claude/tools/tests/test_webtest_skip.py` |
| 0.01 | 1 | `.claude/tools/tests/test_gitx.py` |
| 0.01 | 1 | `.claude/tools/tests/test_scope_record.py` |
| 0.01 | 1 | `.claude/tools/tests/test_split_steps.py` |
| 0.01 | 1 | `.claude/tools/tests/test_skipped_prereview_round.py` |
| 0.01 | 1 | `.claude/tools/tests/test_typing_g2.py` |
| 0.01 | 1 | `.claude/tools/tests/test_escalation_gate_input.py` |
| 0.01 | 1 | `.claude/tools/tests/test_orch_root.py` |
| 0.01 | 1 | `.claude/tools/tests/test_release_files.py` |
| 0.01 | 1 | `.claude/tools/tests/test_hook_commands.py` |
| 0.01 | 1 | `.claude/tools/tests/test_explore.py` |
| 0.01 | 1 | `.claude/tools/tests/test_public_words_baseline.py` |
| 0.01 | 1 | `.claude/tools/tests/test_plan_commands.py` |
| 0.01 | 1 | `.claude/tools/tests/test_escalation_no_routing.py` |

## Comparison with the before (docs/inventory/test-baseline.md)

| Measure | Before (phase 01 tree) | After phases 1-2 (this run) |
|---|---|---|
| Tests collected | 5941 in 660 files | 5906 in 656 files |
| Skipped | 11 | 13 (serial `-rs`); 10 (ptest) |
| Failed (cwd-caused) | 5 files (ptest) | 10 tests (serial); 4 files (ptest) |
| Wall time scripts/dev.sh test | 99.0 s (ptest) | 69.4 s (ptest, job worktree) |
| Wall time scripts/dev.sh cov | 104.2 s (ptest) | 110.6 s (ptest, job worktree) |
| Slowest test | 15.06 s, test_lsp_offline.py ReusedClientTests | 15.07 s, test_lsp_offline.py ReusedClientTests::test_diag_after_edit_reports_fresh_result |

## Commands used

- Collect count: `scripts/dev.sh pytest --collect-only -q -p no:cacheprovider .claude/tools/tests` → 5906 tests in 656 files.
- Serial durations top 60: `scripts/dev.sh pytest -q -p no:cacheprovider --durations=60 .claude/tools/tests` → exit 1, 10 failed (cwd-caused), top 60 above.
- Serial skip count and all durations: `scripts/dev.sh pytest -q -p no:cacheprovider -rs --durations=0 .claude/tools/tests` → exit 1, 10 failed (cwd-caused), 13 skipped, per-file totals above.
- Wall time test: `cs-qrun -- scripts/dev.sh test` → 655 files, 4 failed, 10 skipped, 69.4 s.
- Wall time cov: `cs-qrun -- scripts/dev.sh cov` → 655 files, 4 failed, 10 skipped, 110.6 s.
- Task Test line: `scripts/dev.sh pytest -q -p no:cacheprovider --durations=60 .claude/tools/tests/test_tmp_leak.py` (driver-run, green per driver output; not re-run here).

