# L127: test file times, grouped by cause

## Method (repeat with the same steps)

- Command: the one below, from the repo root. It is the command of the timed run, with one change: the output path is now relative (the run used the same path under the absolute repo root). The run also piped the output through `tail -n 3`.

```
cs-qrun -- python3 -I -c 'import sys,os,time,json,subprocess; sys.path.insert(0,"agent-pipeline/tools"); os.environ.setdefault("ORCH_AGENTS_DIR", os.path.abspath("agent-pipeline/agents")); import ptest; a=ptest.build_parser().parse_args([]); names=ptest.select_files(a.dir,["test_*.py"],ptest.merge_only_tests()); t0=time.time(); res,moved=ptest.run_all(a.dir,names,None,a.jobs); wall=time.time()-t0; rows=[{"file":n,"seconds":round(t,2),"rc":rc} for t,rc,n,*_ in res]; out=".work/backlog-auto-20261228-015606/phases/02-speed/tmp/l127-times.json"; json.dump({"jobs":a.jobs,"cpus":os.cpu_count(),"commit":subprocess.run(["git","rev-parse","--short","HEAD"],capture_output=True,text=True).stdout.strip(),"wall_s":round(wall,1),"moved":moved,"files":rows},open(out,"w"),indent=1); print(len(rows),"files", sum(1 for r in rows if r["rc"]),"failed", round(wall,1),"s jobs",a.jobs,"cpus",os.cpu_count())'
```

- Selection: every `test_*.py` in `agent-pipeline/tools/tests` that `ptest` selects by default. Merge-only files are left out, as `ptest` does.
- Jobs: 2 (the `build_parser` default as this run resolved it; the cap is 8). CPU count: 8.
- Commit: `a8d27d3b` (base of the job worktree, before this report's commit).
- Total wall time: 508.9 s for 1018 files. Sum of per-file seconds: 993.1 s.
- Load: one run only, no repeat. Other sessions may have shared the machine; the times are one sample.
- Exit codes: 24 files returned non-zero in this run (listed in the table). Their seconds are kept. Causes not diagnosed here.

## Slowest files, grouped by cause

Basis: `subprocess` call counts and `git init` lines in each file (grep, not a full read of each test). A file in a group is a judgement from those counts; check it again before a change.

Group (a): starts a program where a direct call would do (at most 8, slowest first):

- test_sync_compare.py (9.39 s): runs a bash script per test.
- test_install_claude_config.py (7.51 s): runs a bash script per test (7 calls).
- test_testrun.py (4.22 s): 22 subprocess calls.
- test_plan_derive.py (4.21 s): 7 subprocess calls.
- test_release_steps.py (3.72 s): 18 subprocess calls.
- test_wt.py (3.31 s): 14 subprocess calls.
- test_live_log.py (3.22 s): 13 subprocess calls.
- test_orch.py (3.14 s): 16 subprocess calls.

Group (b): builds a git repo where one shared template or a fake would do (at most 8, slowest first):

- test_foreign_repo.py (127.47 s, returncode 1): runs `git init` in two tests, and runs `ptest.py` as a real subprocess.
- test_release_branch.py (6.21 s): builds repos with `git init` through the `git` helper (`git(d, "init", ...)`).
- test_merge_wave.py (5.08 s): 5 subprocess calls; runs `git` in the repo roots it builds (`subprocess.run(["git", *cmd], ...)`).
- test_retry_refresh.py (4.32 s): 2 subprocess calls; runs `git -C <repo>` in a repo it builds (`sh(root, ...)` helper).
- test_review_reset.py (4.19 s): 3 subprocess calls; builds the main repo and the job repo with `git add` and commits.
- test_sync_prune.py (3.87 s): builds its repo with `git init` in its setup (`self._git("init", ...)`).

Group (c): other. None of these belongs in (a) or (b):

- test_tmp_leak.py (9.13 s): starts `python -m unittest` and `ptest.py`. A fresh process is needed to see what a whole run leaves in `TMPDIR`.
- test_ptest_db_notice.py (7.13 s): one test calls `ptest.main` on a test file, and `ptest` runs that file in a child process. The other tests call functions directly.
- test_qrun_postgres.py (6.02 s): calls `qrun.main` in the test process. The programs it starts are the commands `qrun` runs and the fake database start script, which are the behaviour under test.
- test_branch_leak.py (5.37 s): runs `git` on the real main checkout (`git rev-parse --git-common-dir`, `git switch`) and builds no repo.
- test_ptest_shard.py (4.46 s) and test_max_tasks.py (4.32 s): a grep for `subprocess` and `sys.executable` finds no line; where their time goes was not read.

## Real-run test per entry script

Entry script: a `.py` file under `agent-pipeline/tools` with an `if __name__ == "__main__"` block. Paths below are relative to that folder; test files are in its `tests` folder.

Method: each test file except test_foreign_repo.py (it reruns other test files in a copy) ran once in its own process, with a trace that recorded the Python programs it started and each `main()` or `__main__` block it entered. One test is named per script; a program run is preferred over an in-process call. An in-process `main()` run can use fakes for outside calls. A script started only through a shell script is not seen by the trace. 87 entry scripts, 12 with no test.

| entry script | test | kind of run |
|---|---|---|
| acceptance_step.py | test_slow_suite.py | `main()` in the test process |
| audit/audit_context.py | test_audit_context_haiku.py | `main()` in the test process |
| audit/audit_enrich.py | test_audit_enrich_write.py | `main()` in the test process |
| audit/audit_report.py | test_audit_context_main.py | `main()` in the test process |
| audit/audit_run.py | test_audit_run.py | `main()` in the test process |
| audit/dev_tools.py | test_dev_tools.py | `main()` in the test process |
| audit/final_check.py | test_final_check.py | `main()` in the test process |
| audit/qualityrun.py | none | not run by any test |
| audit/scans.py | test_scans.py | `main()` in the test process |
| audit/swallow_scan.py | none | not run by any test |
| audit/taskgates.py | none | not run by any test |
| backlog.py | test_backlog_cli.py | `main()` in the test process |
| backlog_loop.py | test_backlog_loop_entry.py | `main()` in the test process |
| brieflint.py | test_brieflint.py | run as a program |
| cmd_guard.py | test_wt_git_error.py | run as a program |
| cmdindex.py | test_cmdindex.py | run as a program |
| commit.py | test_commit.py | `main()` in the test process |
| docs_links.py | test_docs_links.py | `main()` in the test process |
| fix_report.py | test_fixer_report.py | `main()` in the test process |
| index_step.py | test_index_step.py | `main()` in the test process |
| inventory_candidates.py | test_inventory_candidates.py | `main()` in the test process |
| local_settings.py | test_shipped_identity.py | run as a program |
| localmodel/check_bakeoff_result.py | none | not run by any test |
| localmodel/context_eval.py | test_localmodel_evals.py | `main()` in the test process |
| localmodel/escalation_gate.py | test_escalation_gate_gaps.py | `main()` in the test process |
| localmodel/find_eval.py | test_localmodel_evals.py | `main()` in the test process |
| localmodel/localdev.py | test_localdev.py | `main()` in the test process |
| localmodel/plan_context.py | test_plan_context_cli.py | `main()` in the test process |
| localmodel/prereview.py | test_prereview_gaps.py | `main()` in the test process |
| localmodel/replay_gate.py | test_escalation_gate_input.py | `main()` in the test process |
| localmodel/vibe_bakeoff.py | test_vibe_bakeoff.py | `main()` in the test process |
| merge_wave.py | test_merge_wave_main.py | `main()` in the test process |
| model_guard.py | test_model_guard.py | run as a program |
| no_pipeline_literals.py | test_no_pipeline_literals.py | `main()` in the test process |
| ops_steps.py | test_ops_steps.py | `main()` in the test process |
| orch.py | test_orch.py | run as a program |
| pipeline/affected.py | test_affected_names.py | run as a program |
| pipeline/cleanup.py | test_cleanup.py | `main()` in the test process |
| pipeline/cmdindex.py | none | not run by any test |
| pipeline/dev_gate_audit.py | test_dev_gate_audit.py | `main()` in the test process |
| pipeline/lp_share.py | test_ccn_search_units.py | run as a program |
| pipeline/plan_wiring_orphans.py | test_plan_wiring_orphans.py | `main()` in the test process |
| pipeline/pr_findings_audit.py | test_pr_findings_audit.py | `main()` in the test process |
| pipeline/prepare_repo.py | test_prepare_repo.py | `main()` in the test process |
| pipeline/report_preflight.py | test_report_preflight_script.py | run as a program |
| pipeline/review_checks.py | test_job_check_dispatch.py | `main()` in the test process |
| pipeline/scope_list.py | test_scope_list.py | run as a program |
| pipeline/steps_docfix.py | test_docfix_step.py | `main()` in the test process |
| pipeline/steps_finaltest.py | test_gate_run_tmpdir.py | run as a program |
| pipeline/steps_verify.py | none | not run by any test |
| pipeline/worktree_check.py | test_worktree_check.py | `main()` in the test process |
| plan.py | test_plan_notice.py | run as `__main__` in the test process |
| pr_steps.py | test_pr_steps.py | `main()` in the test process |
| ptest.py | test_ptest_nomatch.py | run as a program |
| ptest_unit.py | test_claude_gh_trap.py | run as a program |
| public_words_baseline.py | test_public_words_baseline_script.py | `main()` in the test process |
| qrun.py | test_qrun.py | run as a program |
| research_apply.py | test_research_apply.py | `main()` in the test process |
| retro/ab_caveman.py | test_ab_caveman.py | run as a program |
| retro/agent_cost.py | test_agent_cost.py | `main()` in the test process |
| retro/denials.py | test_retro_denials.py | `main()` in the test process |
| retro/feature_retro.py | test_feature_retro.py | `main()` in the test process |
| retro/incidents.py | none | not run by any test |
| retro/lead_cost.py | none | not run by any test |
| retro/ledger.py | none | not run by any test |
| retro/retro_numbers.py | test_retro_numbers_golden.py | `main()` in the test process |
| retro/stale_findings.py | none | not run by any test |
| retro_lessons_check.py | test_retro_lessons_check.py | `main()` in the test process |
| review_guard.py | test_review_guard.py | run as a program |
| ruff_baseline.py | test_ruff_baseline.py | `main()` in the test process |
| run_summary.py | test_run_summary.py | `main()` in the test process |
| search/ask_code.py | test_ask_code_flow.py | `main()` in the test process |
| search/codesrv.py | test_codesrv_idle.py | `main()` in the test process |
| search/ctxpack.py | none | not run by any test |
| search/local.py | test_local_model_fallback_gaps.py | run as a program |
| search/localq.py | none | not run by any test |
| search/lsp.py | test_lsp.py | run as a program |
| servectl.py | test_servectl.py | run as a program |
| stale_names.py | test_stale_names.py | run as a program |
| testrun.py | test_testrun.py | `main()` in the test process |
| ui_inventory_check.py | test_ui_inventory_check.py | `main()` in the test process |
| ui_shots.py | test_ui_shots.py | `main()` in the test process |
| ux_run.py | test_ux_run.py | `main()` in the test process |
| wave.py | test_live_log.py | run as a program |
| write_guard.py | test_write_guard.py | run as a program |
| wt.py | test_wt.py | `main()` in the test process |
| xtools.py | test_entry_shims.py | run as `__main__` in the test process |

## Full table (every selected file, one run)

| seconds | returncode | file |
|---|---|---|
| 127.47 | 1 | test_foreign_repo.py |
| 9.39 | 0 | test_sync_compare.py |
| 9.13 | 0 | test_tmp_leak.py |
| 7.51 | 0 | test_install_claude_config.py |
| 7.13 | 0 | test_ptest_db_notice.py |
| 6.21 | 0 | test_release_branch.py |
| 6.02 | 0 | test_qrun_postgres.py |
| 5.37 | 0 | test_branch_leak.py |
| 5.08 | 0 | test_merge_wave.py |
| 4.46 | 0 | test_ptest_shard.py |
| 4.32 | 0 | test_retry_refresh.py |
| 4.32 | 0 | test_max_tasks.py |
| 4.22 | 0 | test_testrun.py |
| 4.21 | 0 | test_plan_derive.py |
| 4.19 | 0 | test_review_reset.py |
| 3.87 | 0 | test_sync_prune.py |
| 3.82 | 0 | test_cmdindex.py |
| 3.82 | 0 | test_orch_phases_a.py |
| 3.72 | 0 | test_release_steps.py |
| 3.72 | 0 | test_graph_readiness_dispatch.py |
| 3.71 | 0 | test_stale_names.py |
| 3.39 | 0 | test_plan.py |
| 3.36 | 0 | test_backlog_phased.py |
| 3.32 | 0 | test_plan_prereq.py |
| 3.31 | 0 | test_wt.py |
| 3.3 | 0 | test_servectl.py |
| 3.28 | 0 | test_pipeline_steps_graph.py |
| 3.22 | 0 | test_codesrv_nav.py |
| 3.22 | 0 | test_live_log.py |
| 3.14 | 0 | test_merge_wave_retest.py |
| 3.14 | 0 | test_orch.py |
| 3.1 | 1 | test_ptest.py |
| 3.04 | 0 | test_private_imports.py |
| 2.99 | 0 | test_localq.py |
| 2.9 | 0 | test_task_covers.py |
| 2.87 | 0 | test_lsp_settle_quiet.py |
| 2.84 | 0 | test_wave.py |
| 2.77 | 0 | test_backlog_git.py |
| 2.66 | 0 | test_subprocess_env_home.py |
| 2.66 | 0 | test_plan_insert.py |
| 2.66 | 0 | test_progress.py |
| 2.64 | 0 | test_stage_sequence.py |
| 2.61 | 0 | test_merge_fix_ancestor.py |
| 2.59 | 0 | test_orch_phases_d.py |
| 2.58 | 0 | test_feature.py |
| 2.58 | 0 | test_retry_addendum.py |
| 2.54 | 0 | test_qrun_fakes.py |
| 2.5 | 0 | test_orch_phases_c.py |
| 2.46 | 0 | test_deps_sweep.py |
| 2.42 | 0 | test_dry_run_steps.py |
| 2.41 | 0 | test_fixer_launch.py |
| 2.41 | 0 | test_qrun.py |
| 2.33 | 0 | test_red_base_preflight.py |
| 2.32 | 0 | test_provider_vibe.py |
| 2.3 | 0 | test_ptest_branch_guard.py |
| 2.21 | 0 | test_pr_land_no_cs_spawn.py |
| 2.2 | 0 | test_gates_merge.py |
| 2.19 | 0 | test_gates_parallel.py |
| 2.18 | 0 | test_lsp_pool.py |
| 2.16 | 0 | test_plan_task_cap.py |
| 2.13 | 0 | test_local_merge.py |
| 2.08 | 0 | test_depends.py |
| 1.99 | 0 | test_repo_gate_hits.py |
| 1.98 | 0 | test_ui_shots_steps.py |
| 1.97 | 0 | test_prepare_repo.py |
| 1.97 | 1 | test_gate_db_marker.py |
| 1.96 | 0 | test_pr_steps.py |
| 1.95 | 0 | test_orch_phases_b.py |
| 1.93 | 0 | test_resume_wave_logs.py |
| 1.9 | 0 | test_backlog_run.py |
| 1.88 | 0 | test_plan_check_repo.py |
| 1.84 | 0 | test_pr_layouts.py |
| 1.83 | 0 | test_wave_recover.py |
| 1.81 | 0 | test_codesrv_idle.py |
| 1.8 | 0 | test_gate_hygiene.py |
| 1.78 | 0 | test_driver_heartbeat.py |
| 1.78 | 0 | test_preflight_timeout.py |
| 1.77 | 0 | test_affected_names.py |
| 1.75 | 0 | test_webtest_batches.py |
| 1.74 | 0 | test_gates_final.py |
| 1.73 | 0 | test_final_check.py |
| 1.73 | 0 | test_configuration_facade_guard.py |
| 1.73 | 0 | test_linkguard.py |
| 1.72 | 0 | test_plan_gaps.py |
| 1.71 | 0 | test_claude_run.py |
| 1.7 | 0 | test_retry_merge_chain.py |
| 1.7 | 0 | test_ptest_home_unchanged.py |
| 1.69 | 0 | test_settled_dispatched.py |
| 1.69 | 0 | test_qrun_ptest.py |
| 1.69 | 0 | test_ptest_path.py |
| 1.68 | 0 | test_pr_body.py |
| 1.66 | 0 | test_red_base_known_red.py |
| 1.64 | 0 | test_review_guard.py |
| 1.62 | 0 | test_main_restore.py |
| 1.6 | 0 | test_plan_check_test_paths.py |
| 1.59 | 0 | test_pr_ops_branches.py |
| 1.59 | 0 | test_scans.py |
| 1.57 | 0 | test_retry_pick_conflict.py |
| 1.57 | 0 | test_master_merged_local.py |
| 1.54 | 0 | test_preflight_solo_rerun.py |
| 1.54 | 0 | test_small_batch_audit.py |
| 1.54 | 0 | test_plan_context_phase.py |
| 1.53 | 1 | test_no_task_waves.py |
| 1.52 | 0 | test_plan_ptest_selector.py |
| 1.51 | 0 | test_lsp.py |
| 1.49 | 0 | test_ptest_mutant_red.py |
| 1.48 | 0 | test_review_ccn.py |
| 1.42 | 0 | test_audit_ui_e2e.py |
| 1.4 | 0 | test_nested_stage_branch.py |
| 1.4 | 0 | test_escalate_missing_harness.py |
| 1.39 | 0 | test_audit_run_main.py |
| 1.39 | 0 | test_claude_signals.py |
| 1.39 | 0 | test_merge_regen.py |
| 1.39 | 0 | test_plan_testrun.py |
| 1.38 | 0 | test_steps_names.py |
| 1.37 | 0 | test_sync_claude_config.py |
| 1.37 | 0 | test_localdev.py |
| 1.36 | 0 | test_backlog_queue_wake.py |
| 1.35 | 0 | test_merge_wave_close.py |
| 1.35 | 0 | test_run_capture.py |
| 1.33 | 0 | test_wave_run_no_tasks.py |
| 1.33 | 0 | test_gate_slots.py |
| 1.33 | 0 | test_plan_done_contract.py |
| 1.32 | 0 | test_safeshell.py |
| 1.32 | 0 | test_plan_context_haiku.py |
| 1.3 | 0 | test_acceptance.py |
| 1.29 | 0 | test_release_generic.py |
| 1.29 | 0 | test_verdicts_check_error.py |
| 1.28 | 0 | test_dev_sh_pytest_targets.py |
| 1.27 | 0 | test_testrun_operators.py |
| 1.27 | 0 | test_explore_context_partial.py |
| 1.27 | 0 | test_taskgates_heavy_slot.py |
| 1.26 | 0 | test_retry_conflict.py |
| 1.26 | 0 | test_plan_wave_variants_removed.py |
| 1.26 | 0 | test_finaltest_flaky.py |
| 1.26 | 0 | test_phase_carry.py |
| 1.25 | 0 | test_run_home.py |
| 1.24 | 0 | test_driver_edges.py |
| 1.24 | 0 | test_affected_snapshots.py |
| 1.24 | 0 | test_suite_hygiene.py |
| 1.23 | 0 | test_feature_retro.py |
| 1.23 | 0 | test_shipped_identity.py |
| 1.21 | 0 | test_plan_e2e.py |
| 1.2 | 0 | test_plan_testrun_setup.py |
| 1.2 | 0 | test_qrun_skips.py |
| 1.2 | 0 | test_ptest_nomatch.py |
| 1.19 | 0 | test_plan_batch.py |
| 1.18 | 0 | test_public_words_repo.py |
| 1.18 | 0 | test_plan_check_stage.py |
| 1.17 | 0 | test_plan_check_new_rules_mounted.py |
| 1.16 | 1 | test_module_shape.py |
| 1.16 | 0 | test_plan_check_docs_free.py |
| 1.16 | 0 | test_plan_derive_edit.py |
| 1.16 | 0 | test_driver_script.py |
| 1.15 | 0 | test_reviewer_env.py |
| 1.15 | 0 | test_qrun_mutation_root.py |
| 1.15 | 0 | test_scratch_isolation.py |
| 1.14 | 0 | test_retry_pick.py |
| 1.13 | 0 | test_triggers_signals.py |
| 1.12 | 0 | test_backlog_convert.py |
| 1.12 | 0 | test_audit_brief_scope.py |
| 1.11 | 0 | test_local_nav_route.py |
| 1.11 | 0 | test_plan_depends_line.py |
| 1.11 | 0 | test_plan_task_headers.py |
| 1.1 | 0 | test_vibe_bakeoff.py |
| 1.1 | 0 | test_graph_hold_unmerged.py |
| 1.1 | 0 | test_codesrv_paths.py |
| 1.1 | 0 | test_cleanup_branches.py |
| 1.09 | 0 | test_fix_origin.py |
| 1.09 | 0 | test_plan_testcmd_isolated_pytest.py |
| 1.09 | 0 | test_run_notice.py |
| 1.09 | 0 | test_plan_run_lock.py |
| 1.09 | 0 | test_phases_hand_merge_docs_base.py |
| 1.09 | 0 | test_final_check_base_tier.py |
| 1.08 | 0 | test_report_only_fix_round.py |
| 1.07 | 0 | test_wt_merge_lock.py |
| 1.07 | 0 | test_session_routing.py |
| 1.07 | 0 | test_ux_run.py |
| 1.07 | 0 | test_maincheck.py |
| 1.07 | 0 | test_plan_gaps_open.py |
| 1.07 | 0 | test_maindirt_autoclear.py |
| 1.06 | 0 | test_sec_audit_gate.py |
| 1.05 | 0 | test_retry_dispatch_line.py |
| 1.05 | 0 | test_briefs_docs_rule.py |
| 1.04 | 0 | test_work_branch_lifecycle.py |
| 1.04 | 0 | test_findings_block.py |
| 1.04 | 0 | test_dev_tools.py |
| 1.03 | 0 | test_blocked_notice.py |
| 1.02 | 0 | test_merge_retry_gate_only.py |
| 1.02 | 0 | test_lsp_offline.py |
| 1.02 | 0 | test_backlog_send.py |
| 1.02 | 0 | test_no_repo_relative_claude.py |
| 1.02 | 0 | test_plan_check_worktree_path.py |
| 1.01 | 0 | test_pr_poll_log.py |
| 1.01 | 0 | test_phase_base.py |
| 1.01 | 0 | test_fix_plan_newest_report.py |
| 1.01 | 0 | test_write_guard.py |
| 1.01 | 0 | test_spec_conflict.py |
| 1.0 | 0 | test_testrun_changed.py |
| 1.0 | 0 | test_wt_commit_noworktree.py |
| 1.0 | 0 | test_driver_script_timeout_blocked.py |
| 1.0 | 0 | test_brief_worktree_cwd.py |
| 1.0 | 0 | test_unreported_auto_retry.py |
| 1.0 | 0 | test_write_guard_outputs.py |
| 0.99 | 0 | test_entry_max_waves_alias.py |
| 0.99 | 0 | test_graph_merge_retry_ids.py |
| 0.99 | 0 | test_configuration_lazy.py |
| 0.99 | 0 | test_pr_ops_names.py |
| 0.99 | 0 | test_briefs_rules.py |
| 0.98 | 0 | test_acceptance_row_counts.py |
| 0.97 | 0 | test_webtest_report_brief.py |
| 0.95 | 0 | test_briefs_mutation_rule.py |
| 0.95 | 0 | test_acceptance_pr_body_file.py |
| 0.95 | 0 | test_plan_review_feature.py |
| 0.95 | 0 | test_lp_wiring.py |
| 0.95 | 0 | test_report_tasks.py |
| 0.95 | 0 | test_retry_blocked_check.py |
| 0.95 | 0 | test_plan_ui_flag.py |
| 0.95 | 0 | test_worktree_check.py |
| 0.95 | 0 | test_plan_amend.py |
| 0.95 | 0 | test_merger_empty_squash.py |
| 0.94 | 0 | test_plan_parallel.py |
| 0.94 | 0 | test_plan_notice.py |
| 0.94 | 0 | test_briefs_dbstart.py |
| 0.94 | 0 | test_nit_tier.py |
| 0.93 | 0 | test_plan_ux_flows_error.py |
| 0.93 | 0 | test_taskgates_docs_only.py |
| 0.93 | 0 | test_plan_context_cli.py |
| 0.93 | 0 | test_audit_remit.py |
| 0.92 | 0 | test_cleanup.py |
| 0.92 | 1 | test_claude_gh_trap.py |
| 0.92 | 0 | test_graph_merge_units.py |
| 0.92 | 0 | test_phase_audit.py |
| 0.92 | 0 | test_scope_step.py |
| 0.92 | 0 | test_retry_rebase_block.py |
| 0.92 | 0 | test_provider_metrics.py |
| 0.91 | 0 | test_plan_multi_glob.py |
| 0.91 | 0 | test_plan_phase_prefix.py |
| 0.91 | 0 | test_agent_scope_rule.py |
| 0.9 | 0 | test_briefs_done_proof.py |
| 0.9 | 0 | test_step_state_parity.py |
| 0.9 | 0 | test_fix_plan_fresh.py |
| 0.9 | 0 | test_verdict_roles.py |
| 0.9 | 0 | test_plan_carried_notes.py |
| 0.9 | 0 | test_pipeline_moved.py |
| 0.9 | 0 | test_retry_conflict_no_dev.py |
| 0.9 | 0 | test_empty_dev_end.py |
| 0.89 | 0 | test_plan_filing_paths.py |
| 0.89 | 0 | test_docs_step_modules.py |
| 0.89 | 0 | test_wt_commit_no_index.py |
| 0.89 | 0 | test_briefs_commit_early.py |
| 0.89 | 1 | test_tests_syspath_guard.py |
| 0.89 | 0 | test_repo_null.py |
| 0.89 | 0 | test_plan_run_fix_refusal.py |
| 0.89 | 0 | test_shared_wiring.py |
| 0.88 | 0 | test_gates.py |
| 0.88 | 0 | test_lead_returns.py |
| 0.88 | 0 | test_maincheck_writer.py |
| 0.88 | 0 | test_plan_mode_field.py |
| 0.88 | 0 | test_session_procs.py |
| 0.88 | 0 | test_merge_fix_rounds.py |
| 0.87 | 0 | test_testrun_no_commit.py |
| 0.87 | 0 | test_plan_fix_work_root.py |
| 0.87 | 0 | test_busy_report.py |
| 0.87 | 0 | test_entry_shims.py |
| 0.87 | 0 | test_brief_shell_rules.py |
| 0.87 | 0 | test_audit_context_changed_syms.py |
| 0.87 | 0 | test_orch_skip_reminder.py |
| 0.87 | 0 | test_merge_dedup.py |
| 0.87 | 0 | test_plan_model_flag.py |
| 0.86 | 0 | test_testrun_changed_mixed.py |
| 0.86 | 0 | test_task_gates.py |
| 0.86 | 0 | test_arch_nits.py |
| 0.86 | 0 | test_swallow_audit.py |
| 0.86 | 0 | test_manual_wave_asks.py |
| 0.85 | 0 | test_wave_preflight.py |
| 0.85 | 0 | test_vibe_compound_lines.py |
| 0.85 | 0 | test_entry_aliases.py |
| 0.85 | 1 | test_warm_index.py |
| 0.85 | 0 | test_testrun_no_doc_gates.py |
| 0.85 | 0 | test_ops_steps.py |
| 0.85 | 0 | test_gate_secrets_binary.py |
| 0.85 | 0 | test_lsp_sync.py |
| 0.85 | 0 | test_pr_findings_rounds.py |
| 0.84 | 0 | test_backlog_loop_entry.py |
| 0.84 | 0 | test_wave_blocked_copy.py |
| 0.84 | 0 | test_driver_no_path_block.py |
| 0.84 | 0 | test_plan_convert.py |
| 0.84 | 0 | test_brief_code_nav.py |
| 0.84 | 0 | test_graph_merge_skip.py |
| 0.84 | 0 | test_plan_pins.py |
| 0.83 | 0 | test_skipped_prereview_round.py |
| 0.83 | 0 | test_no_fix_webtest.py |
| 0.83 | 0 | test_orch_root.py |
| 0.83 | 0 | test_vibe_no_verdict_retry.py |
| 0.83 | 0 | test_prereview.py |
| 0.82 | 0 | test_routing_log_opus.py |
| 0.82 | 0 | test_local_model_fallback_gaps.py |
| 0.82 | 0 | test_driver_reexec.py |
| 0.82 | 0 | test_plan_check_ignored_done.py |
| 0.82 | 0 | test_brief_task_path.py |
| 0.81 | 0 | test_prompt_move.py |
| 0.81 | 0 | test_ab_caveman.py |
| 0.81 | 0 | test_worktree_nested_ignored.py |
| 0.81 | 0 | test_pyproject_entry_points.py |
| 0.81 | 0 | test_merge_final_units.py |
| 0.81 | 0 | test_plan_no_stress.py |
| 0.81 | 0 | test_atomic_writes.py |
| 0.81 | 0 | test_report_preflight_script.py |
| 0.8 | 0 | test_skip_job_branch.py |
| 0.8 | 0 | test_search_local_errors.py |
| 0.8 | 0 | test_wt_commit_dir_hint.py |
| 0.8 | 0 | test_release_notes.py |
| 0.8 | 0 | test_wip_commit_no_report.py |
| 0.8 | 0 | test_audit_save_reply.py |
| 0.8 | 0 | test_backlog_driver_refusal.py |
| 0.8 | 0 | test_ops_preflight.py |
| 0.8 | 0 | test_plan_wiring_step.py |
| 0.8 | 0 | test_phase_context_haiku.py |
| 0.79 | 0 | test_driver_mutation_timeout.py |
| 0.79 | 0 | test_pr_dep_fix.py |
| 0.79 | 0 | test_dev_scope_brief.py |
| 0.79 | 0 | test_util_state_writes.py |
| 0.79 | 0 | test_acceptance_env.py |
| 0.79 | 0 | test_vibe_wt_path.py |
| 0.79 | 0 | test_plan_start_gate.py |
| 0.79 | 0 | test_maincheck_revert.py |
| 0.78 | 0 | test_retry_from_review_clears.py |
| 0.78 | 0 | test_backlog_wake.py |
| 0.78 | 0 | test_install_check.py |
| 0.78 | 0 | test_worktree_merge_partial.py |
| 0.78 | 0 | test_lead_context.py |
| 0.78 | 0 | test_localdev_paths.py |
| 0.78 | 0 | test_plan_known_red_cli.py |
| 0.78 | 0 | test_merge_wave_main.py |
| 0.78 | 0 | test_plan_neg_tag.py |
| 0.78 | 0 | test_steps_dispatch_no_commit.py |
| 0.78 | 0 | test_session_cwd.py |
| 0.78 | 0 | test_wave_residue.py |
| 0.78 | 0 | test_plan_run_stale_reports.py |
| 0.77 | 0 | test_wt_git_error.py |
| 0.77 | 0 | test_audit_escalate.py |
| 0.77 | 0 | test_fix_stale.py |
| 0.77 | 0 | test_done_when_full_gate.py |
| 0.77 | 0 | test_coverage_env.py |
| 0.77 | 0 | test_keep_reason_gate.py |
| 0.76 | 0 | test_session_end_event.py |
| 0.76 | 0 | test_tmp_sweep.py |
| 0.76 | 0 | test_flag_resolved.py |
| 0.76 | 0 | test_plan_research_web.py |
| 0.76 | 0 | test_plan_check_brief_rules.py |
| 0.76 | 0 | test_worktree_refresh_conflict.py |
| 0.75 | 0 | test_schedule_replay.py |
| 0.75 | 0 | test_driver_robustness.py |
| 0.75 | 0 | test_retry_pick_history.py |
| 0.75 | 0 | test_qrun_tmpbase.py |
| 0.75 | 0 | test_empty_report_recovery.py |
| 0.75 | 0 | test_cli_wave.py |
| 0.75 | 0 | test_pre_review_checks.py |
| 0.75 | 0 | test_plan_ui_e2e.py |
| 0.75 | 0 | test_plan_check_mounts.py |
| 0.75 | 0 | test_backlog_move.py |
| 0.75 | 0 | test_plan_outputs_abs.py |
| 0.74 | 0 | test_pr_ready_gates.py |
| 0.74 | 0 | test_dev_gate_brief.py |
| 0.74 | 0 | test_report_path.py |
| 0.74 | 0 | test_report_marks_briefs.py |
| 0.74 | 0 | test_agent_model_tables.py |
| 0.74 | 0 | test_public_words_report.py |
| 0.74 | 0 | test_plan_run_brief.py |
| 0.73 | 0 | test_wave_resume_merged_pr.py |
| 0.73 | 0 | test_plan_testrun_red_base.py |
| 0.73 | 0 | test_plan_gap_cause.py |
| 0.73 | 0 | test_nits_store.py |
| 0.73 | 0 | test_plan_inputs_after_outputs.py |
| 0.73 | 0 | test_release_head_files.py |
| 0.73 | 0 | test_audit_context_main.py |
| 0.73 | 0 | test_fixer_retry_write.py |
| 0.73 | 0 | test_cli_orch.py |
| 0.73 | 0 | test_worktree.py |
| 0.72 | 0 | test_stage_recall_packs.py |
| 0.72 | 0 | test_scope_list.py |
| 0.72 | 0 | test_retro_numbers_lead.py |
| 0.72 | 0 | test_plan_check_outputs_in_worktree.py |
| 0.72 | 0 | test_done_when_manual.py |
| 0.72 | 0 | test_plan_publish_line.py |
| 0.72 | 0 | test_release_template_keys.py |
| 0.72 | 0 | test_claude_args_dir.py |
| 0.72 | 0 | test_final_test_rerun.py |
| 0.72 | 0 | test_graph_decide_branches.py |
| 0.72 | 0 | test_plan_docs_wave.py |
| 0.72 | 0 | test_lead_cost.py |
| 0.72 | 0 | test_dev_mode_repair.py |
| 0.71 | 0 | test_plan_gap_repeat.py |
| 0.71 | 0 | test_plan_allowed_commands.py |
| 0.71 | 0 | test_plan_phase_before.py |
| 0.71 | 0 | test_done_when_timeout.py |
| 0.71 | 0 | test_retry_dirty_refuse.py |
| 0.71 | 0 | test_ask_code_query.py |
| 0.71 | 0 | test_plan_run_hardening.py |
| 0.71 | 0 | test_worktree_setup.py |
| 0.71 | 1 | test_quickstart.py |
| 0.71 | 0 | test_backlog_state.py |
| 0.7 | 0 | test_plan_context_silent.py |
| 0.7 | 0 | test_plan_check_preflight.py |
| 0.7 | 0 | test_worktree_refresh_untracked.py |
| 0.7 | 0 | test_escalation_ladder.py |
| 0.7 | 0 | test_sync_caveman.py |
| 0.7 | 0 | test_audit_cost_caps.py |
| 0.7 | 0 | test_skip_timed_out.py |
| 0.7 | 0 | test_cli_orch_wt_guard.py |
| 0.7 | 0 | test_briefs_helpers.py |
| 0.7 | 0 | test_vibe_report_only.py |
| 0.7 | 1 | test_line_length_gate.py |
| 0.7 | 0 | test_orch_report_replace.py |
| 0.7 | 0 | test_acceptance_log.py |
| 0.69 | 0 | test_driver_stop_rerun.py |
| 0.69 | 0 | test_plan_outputs_report.py |
| 0.69 | 0 | test_progress_provider.py |
| 0.69 | 0 | test_orch_unreported.py |
| 0.69 | 0 | test_plan_acceptance_none.py |
| 0.69 | 0 | test_audit_context_haiku.py |
| 0.69 | 0 | test_plan_commands.py |
| 0.69 | 0 | test_run_tokens.py |
| 0.69 | 0 | test_driver_test_workers.py |
| 0.69 | 0 | test_orch_retry_progress.py |
| 0.69 | 0 | test_audit_suppressions.py |
| 0.69 | 0 | test_plan_affected_union.py |
| 0.69 | 0 | test_plan_edit_affected.py |
| 0.68 | 0 | test_steps_research_import.py |
| 0.68 | 0 | test_plan_edit_pinned.py |
| 0.68 | 0 | test_tool_literals.py |
| 0.68 | 0 | test_fix_plan_check.py |
| 0.68 | 0 | test_gate_tail.py |
| 0.68 | 0 | test_retry_task_edit.py |
| 0.68 | 0 | test_graph_merge_batches.py |
| 0.68 | 0 | test_plan_run_gaps_final.py |
| 0.68 | 0 | test_qrun_sweep.py |
| 0.68 | 0 | test_qrun_env.py |
| 0.68 | 0 | test_guard_fail_closed.py |
| 0.68 | 0 | test_leads_slices.py |
| 0.67 | 0 | test_tasks_file_depends.py |
| 0.67 | 0 | test_phase_context_local_down.py |
| 0.67 | 0 | test_source_files_dotdirs.py |
| 0.67 | 0 | test_manual_review.py |
| 0.67 | 0 | test_plan_check_scan_skip.py |
| 0.67 | 0 | test_context_fallback.py |
| 0.67 | 0 | test_claude_transcript_counts.py |
| 0.67 | 0 | test_plan_limit_rule.py |
| 0.67 | 0 | test_stage_resolve.py |
| 0.67 | 0 | test_plan_shell_syntax.py |
| 0.67 | 0 | test_retry_verify.py |
| 0.67 | 0 | test_wave_order.py |
| 0.67 | 0 | test_scan_helpers.py |
| 0.67 | 0 | test_vibe_blocked_report.py |
| 0.67 | 0 | test_graph_merge_modify_delete.py |
| 0.66 | 0 | test_pr_gates_repeat.py |
| 0.66 | 0 | test_plan_fix_guard.py |
| 0.66 | 0 | test_plan_rules_scope.py |
| 0.66 | 0 | test_retry_note_help.py |
| 0.66 | 0 | test_link_private.py |
| 0.66 | 0 | test_plan_backup.py |
| 0.66 | 0 | test_event_cause_writers.py |
| 0.66 | 0 | test_sync_script.py |
| 0.66 | 0 | test_preflight_gate_env.py |
| 0.66 | 0 | test_nested_repo_single_source.py |
| 0.66 | 0 | test_gate_source_guards.py |
| 0.66 | 0 | test_briefs_headless_grep.py |
| 0.65 | 0 | test_privacy_hooks.py |
| 0.65 | 0 | test_worktree_refresh.py |
| 0.65 | 0 | test_plan_run_steps.py |
| 0.65 | 0 | test_plan_context_paths.py |
| 0.65 | 0 | test_subject_table.py |
| 0.65 | 0 | test_routing_log_dispatch.py |
| 0.65 | 0 | test_plan_shape_pins.py |
| 0.65 | 0 | test_metrics_session_fields.py |
| 0.65 | 0 | test_dev_sh_ccn.py |
| 0.65 | 0 | test_script_timeout.py |
| 0.65 | 0 | test_plan_depends_check.py |
| 0.65 | 0 | test_swallow_toplevel.py |
| 0.65 | 0 | test_plan_replan.py |
| 0.65 | 0 | test_plan_hub_chain.py |
| 0.65 | 0 | test_tool_probe_plan.py |
| 0.64 | 0 | test_plan_parallel_files.py |
| 0.64 | 0 | test_event_cause_routes.py |
| 0.64 | 0 | test_stale_findings.py |
| 0.64 | 1 | test_queue_isolation.py |
| 0.64 | 0 | test_plan_acceptance_cmd.py |
| 0.64 | 0 | test_docs_step_links.py |
| 0.64 | 0 | test_retry_prereq_warning.py |
| 0.64 | 0 | test_gate_record.py |
| 0.64 | 0 | test_sockwait.py |
| 0.64 | 0 | test_provider_fallback.py |
| 0.64 | 0 | test_plan_fix_shared.py |
| 0.64 | 0 | test_search_shape.py |
| 0.64 | 0 | test_plan_phase_overlap.py |
| 0.63 | 0 | test_graph_landing_cutoff.py |
| 0.63 | 0 | test_launch_note_docs.py |
| 0.63 | 0 | test_orch_name.py |
| 0.63 | 0 | test_report_marks_record.py |
| 0.63 | 0 | test_plan_check_test_lines.py |
| 0.63 | 0 | test_explore.py |
| 0.63 | 0 | test_report_preflight.py |
| 0.63 | 0 | test_git_names.py |
| 0.63 | 0 | test_limits_measure.py |
| 0.63 | 0 | test_backlog_cli.py |
| 0.63 | 0 | test_plan_format.py |
| 0.63 | 1 | test_ruff_rule_plw.py |
| 0.63 | 0 | test_backlog_chain.py |
| 0.63 | 0 | test_fix_plan_cite_rule.py |
| 0.63 | 0 | test_release_changelog.py |
| 0.63 | 0 | test_job_check_dispatch.py |
| 0.63 | 0 | test_retry_sonnet.py |
| 0.62 | 0 | test_routed_counter.py |
| 0.62 | 0 | test_audit_parallel.py |
| 0.62 | 0 | test_gate_artifacts_wiring.py |
| 0.62 | 0 | test_launch_form.py |
| 0.62 | 0 | test_plan_steps.py |
| 0.62 | 0 | test_gate_not_started.py |
| 0.62 | 0 | test_plan_cli_marks.py |
| 0.62 | 0 | test_plan_check_network.py |
| 0.62 | 0 | test_gatewatch.py |
| 0.62 | 0 | test_testrun_maindirt.py |
| 0.62 | 0 | test_backlog_file.py |
| 0.62 | 0 | test_release_title_seam.py |
| 0.62 | 0 | test_agent_cost.py |
| 0.61 | 0 | test_plan_review_variants.py |
| 0.61 | 0 | test_slot_scheduler.py |
| 0.61 | 0 | test_backlog_gh_token.py |
| 0.61 | 0 | test_plan_context.py |
| 0.61 | 0 | test_webtest_report_step.py |
| 0.61 | 0 | test_retry_note_limit.py |
| 0.61 | 0 | test_vibe_guard.py |
| 0.61 | 0 | test_gate_cov_exit.py |
| 0.61 | 0 | test_ptest_gitx.py |
| 0.61 | 0 | test_release_bump_recompute.py |
| 0.61 | 0 | test_reviewer_shortcuts.py |
| 0.61 | 0 | test_cmdindex_safety.py |
| 0.61 | 0 | test_retro_followups.py |
| 0.61 | 0 | test_audit_enrich_write.py |
| 0.61 | 0 | test_swallow_search_lsp.py |
| 0.61 | 0 | test_configuration_facade.py |
| 0.61 | 0 | test_prereview_fixes.py |
| 0.6 | 0 | test_backlog_gh_refusal.py |
| 0.6 | 0 | test_plan_run_reuse_guard.py |
| 0.6 | 0 | test_e1.py |
| 0.6 | 0 | test_extra_review_round.py |
| 0.6 | 0 | test_plan_check_feature_golden.py |
| 0.6 | 0 | test_plan_webtest_paths.py |
| 0.6 | 0 | test_settings_template.py |
| 0.6 | 0 | test_merge_wave_durable_skip.py |
| 0.6 | 0 | test_index_step.py |
| 0.6 | 0 | test_graph_reopen_after_cleanup.py |
| 0.6 | 0 | test_finish_phase.py |
| 0.6 | 0 | test_plan_brief_rules_text.py |
| 0.6 | 0 | test_ask_code_flow.py |
| 0.59 | 0 | test_plan_testcmd_gate_usage.py |
| 0.59 | 0 | test_plan_testcmd.py |
| 0.59 | 0 | test_audit_archive.py |
| 0.59 | 0 | test_web_check_skip.py |
| 0.59 | 0 | test_pr_ops_ci_unavailable.py |
| 0.59 | 0 | test_plan_review_run.py |
| 0.59 | 0 | test_backlog_timer.py |
| 0.59 | 0 | test_literals_settings.py |
| 0.59 | 0 | test_pr_ready_report.py |
| 0.59 | 1 | test_ruff_baseline_plr0913.py |
| 0.59 | 0 | test_gate_workers.py |
| 0.58 | 0 | test_leads_related.py |
| 0.58 | 0 | test_audit_diff_range.py |
| 0.58 | 0 | test_webtest_skip.py |
| 0.58 | 0 | test_worktree_exec_bit.py |
| 0.58 | 0 | test_pr_units.py |
| 0.58 | 0 | test_slow_suite.py |
| 0.58 | 0 | test_research_apply.py |
| 0.58 | 0 | test_routing_log_cost.py |
| 0.58 | 0 | test_backlog_landed.py |
| 0.58 | 0 | test_plan_delete_users.py |
| 0.58 | 0 | test_worktree_refresh_applied.py |
| 0.58 | 0 | test_event_links.py |
| 0.58 | 0 | test_remit_split.py |
| 0.58 | 0 | test_public_words_baseline_script.py |
| 0.58 | 0 | test_claude_pgid.py |
| 0.57 | 0 | test_pr_ci_log_tail.py |
| 0.57 | 0 | test_worktree_mode.py |
| 0.57 | 0 | test_plan_quotes.py |
| 0.57 | 0 | test_stage_init_finished.py |
| 0.57 | 0 | test_json_extract.py |
| 0.57 | 0 | test_blocked_dev_verify.py |
| 0.57 | 0 | test_wt_commit_exec_bit.py |
| 0.57 | 0 | test_worktree_subject.py |
| 0.57 | 0 | test_orch_report_override.py |
| 0.57 | 0 | test_cli_plan.py |
| 0.57 | 0 | test_extra_tools_cli.py |
| 0.57 | 0 | test_rework_ladder.py |
| 0.57 | 0 | test_env_repair.py |
| 0.57 | 0 | test_audit_slice.py |
| 0.56 | 0 | test_plan_testcmd_chain.py |
| 0.56 | 0 | test_phases.py |
| 0.56 | 0 | test_shared_constants.py |
| 0.56 | 0 | test_event_cause.py |
| 0.56 | 0 | test_guard_files_preflight.py |
| 0.56 | 0 | test_public_words_base.py |
| 0.55 | 0 | test_verdicts_stub.py |
| 0.55 | 0 | test_plan_check_git.py |
| 0.55 | 0 | test_pr_conflict_and_read_retry.py |
| 0.55 | 0 | test_stale_check_docs.py |
| 0.55 | 0 | test_plan_check_ops_record.py |
| 0.55 | 0 | test_plan_e2e_exempt.py |
| 0.55 | 0 | test_gate_run_tmpdir.py |
| 0.55 | 0 | test_plan_rules.py |
| 0.55 | 0 | test_testrun_affected.py |
| 0.55 | 0 | test_util_jsonl.py |
| 0.55 | 0 | test_gate_veto_marker.py |
| 0.55 | 0 | test_lp_errors.py |
| 0.55 | 0 | test_registry_files.py |
| 0.55 | 0 | test_worktree_names.py |
| 0.55 | 0 | test_plan_error_review.py |
| 0.55 | 0 | test_research_steps.py |
| 0.55 | 0 | test_stuck_reminder.py |
| 0.55 | 0 | test_batch_folder_cleanup.py |
| 0.55 | 0 | test_pipeline_json_paths.py |
| 0.55 | 0 | test_hook_messages_guards.py |
| 0.55 | 0 | test_briefs_tuning.py |
| 0.55 | 0 | test_event_links_steps.py |
| 0.55 | 0 | test_plan_lint.py |
| 0.55 | 0 | test_pr_ready_parallel.py |
| 0.55 | 0 | test_related_files.py |
| 0.55 | 0 | test_wt_commit_mode_only.py |
| 0.54 | 0 | test_retry_note_lint.py |
| 0.54 | 0 | test_vibe_confine_dev_calls.py |
| 0.54 | 0 | test_ask_tail_escape.py |
| 0.54 | 0 | test_ui_shots.py |
| 0.54 | 0 | test_event_cause_steps.py |
| 0.54 | 0 | test_plan_testroot_config.py |
| 0.54 | 0 | test_pr_ready_findings.py |
| 0.54 | 0 | test_lint_config.py |
| 0.54 | 0 | test_ci_log_quoted.py |
| 0.54 | 0 | test_plan_check_scope.py |
| 0.54 | 0 | test_json_prompts.py |
| 0.54 | 0 | test_pr_findings_audit.py |
| 0.54 | 0 | test_plan_outputs.py |
| 0.54 | 0 | test_leads_for_runs.py |
| 0.54 | 0 | test_prompt_leads.py |
| 0.54 | 0 | test_plan_tests_use_helper.py |
| 0.54 | 0 | test_audit_freshness.py |
| 0.54 | 0 | test_ledger.py |
| 0.54 | 0 | test_guidelines_brief.py |
| 0.54 | 0 | test_escalation_gate_input.py |
| 0.53 | 0 | test_configuration_settings_p4.py |
| 0.53 | 0 | test_plan_wiring_orphans.py |
| 0.53 | 0 | test_webtest_preflight.py |
| 0.53 | 0 | test_acceptance_timing.py |
| 0.53 | 0 | test_backlog_queue_feature.py |
| 0.53 | 0 | test_plan_size_pins.py |
| 0.53 | 0 | test_pr_ops_check_runs.py |
| 0.53 | 0 | test_plan_docs_target.py |
| 0.53 | 0 | test_review_guard_report.py |
| 0.53 | 0 | test_plan_check_zero_tests.py |
| 0.53 | 0 | test_pr_ready_head.py |
| 0.53 | 0 | test_gate_artifacts.py |
| 0.53 | 0 | test_plan_shared_waves.py |
| 0.53 | 0 | test_pr_merge_recheck.py |
| 0.53 | 0 | test_dev_sh_sync.py |
| 0.52 | 0 | test_gate_ci_path.py |
| 0.52 | 0 | test_worktree_regen_setup.py |
| 0.52 | 0 | test_audit_sec_alerts.py |
| 0.52 | 0 | test_brief_report_prose.py |
| 0.52 | 0 | test_ccn_search_units.py |
| 0.52 | 0 | test_audit_run.py |
| 0.52 | 0 | test_release_selfcfg.py |
| 0.52 | 0 | test_run_firewall.py |
| 0.52 | 0 | test_steps_core.py |
| 0.52 | 0 | test_plan_check_publish_recipe.py |
| 0.52 | 0 | test_step_kind_readers.py |
| 0.52 | 0 | test_docs_join_check.py |
| 0.52 | 0 | test_preflight.py |
| 0.52 | 0 | test_gate_time_growth.py |
| 0.52 | 0 | test_agent_files.py |
| 0.52 | 0 | test_vibe_confine_quoted_redirect.py |
| 0.52 | 0 | test_plan_row_sharing.py |
| 0.52 | 0 | test_plan_wave_chain.py |
| 0.51 | 0 | test_webtest_fallback.py |
| 0.51 | 0 | test_driver_wait_signals.py |
| 0.51 | 0 | test_localmodel_evals.py |
| 0.51 | 0 | test_event_cause_history.py |
| 0.51 | 0 | test_verdicts_finding_lines.py |
| 0.51 | 0 | test_plan_ops_inputs.py |
| 0.51 | 0 | test_dispatch_task.py |
| 0.51 | 0 | test_plan_acceptance_run_none.py |
| 0.51 | 0 | test_dev_gate_audit.py |
| 0.5 | 0 | test_vibe_recursive_readonly.py |
| 0.5 | 0 | test_qrun_prune.py |
| 0.5 | 0 | test_plan_report_claims.py |
| 0.5 | 0 | test_worktrees_bridge.py |
| 0.5 | 0 | test_worktree_manifest.py |
| 0.5 | 1 | test_child_leak.py |
| 0.5 | 0 | test_prereview_gaps.py |
| 0.5 | 0 | test_plan_testcmd_qrun_glob.py |
| 0.5 | 0 | test_fixer_retry_reset.py |
| 0.5 | 0 | test_ux_shots_args.py |
| 0.5 | 0 | test_changelog_text.py |
| 0.5 | 0 | test_audit_diff_slices.py |
| 0.5 | 0 | test_plan_problem.py |
| 0.49 | 0 | test_audit_context_sort.py |
| 0.49 | 0 | test_swallow_localmodel_a.py |
| 0.49 | 0 | test_plan_check_exists.py |
| 0.49 | 0 | test_agent_temp_rule.py |
| 0.49 | 0 | test_leads_empty_and_goal.py |
| 0.49 | 1 | test_ruff_baseline.py |
| 0.49 | 0 | test_ci_poll_wait.py |
| 0.49 | 0 | test_plan_affected.py |
| 0.49 | 0 | test_plan_check_required_checks.py |
| 0.49 | 0 | test_republish_recipe.py |
| 0.49 | 0 | test_limit_probe.py |
| 0.49 | 0 | test_output_protected_names.py |
| 0.48 | 0 | test_work_path.py |
| 0.48 | 0 | test_no_line_cites.py |
| 0.48 | 0 | test_plan_nonrepo.py |
| 0.48 | 0 | test_plan_affected_set.py |
| 0.48 | 0 | test_qualityrun.py |
| 0.48 | 0 | test_claude_flags.py |
| 0.48 | 0 | test_configuration.py |
| 0.48 | 0 | test_plan_check_toolcmd.py |
| 0.48 | 0 | test_retro_consistency.py |
| 0.48 | 0 | test_vibe_refusal_repeat.py |
| 0.48 | 0 | test_no_literal_paths.py |
| 0.48 | 0 | test_webtest_build.py |
| 0.48 | 0 | test_ci_poll.py |
| 0.48 | 0 | test_graph_ready.py |
| 0.48 | 0 | test_briefs_header.py |
| 0.47 | 0 | test_wave_stale_sessions.py |
| 0.47 | 0 | test_report_marks_plan.py |
| 0.47 | 0 | test_commit.py |
| 0.47 | 0 | test_retry_note_allowed_path.py |
| 0.47 | 0 | test_pr_open_title.py |
| 0.47 | 0 | test_pr_ci_fallback.py |
| 0.47 | 0 | test_plan_cov_test.py |
| 0.47 | 0 | test_vibe_prompt.py |
| 0.47 | 0 | test_ci_drift.py |
| 0.46 | 0 | test_session_fields_wired.py |
| 0.46 | 0 | test_plan_context_tests.py |
| 0.46 | 0 | test_swallow_localmodel_b.py |
| 0.46 | 0 | test_git_paths.py |
| 0.46 | 0 | test_plan_ui_flag_check.py |
| 0.46 | 0 | test_report_marks_history.py |
| 0.46 | 0 | test_brieflint.py |
| 0.46 | 0 | test_denials.py |
| 0.46 | 0 | test_typing_groups.py |
| 0.46 | 0 | test_event_links_merge.py |
| 0.45 | 0 | test_pr_checks_actions_settled.py |
| 0.45 | 0 | test_plan_testcmd_subst.py |
| 0.45 | 0 | test_escalation_gate.py |
| 0.45 | 0 | test_pipeline_readme.py |
| 0.45 | 0 | test_gate_record_timing.py |
| 0.45 | 0 | test_plan_scan_tool.py |
| 0.45 | 0 | test_guidelines_digest.py |
| 0.45 | 0 | test_cmd_guard_cdgit.py |
| 0.45 | 0 | test_pr_checks_stuck_pending.py |
| 0.45 | 1 | test_ruff_baseline_plr0911.py |
| 0.45 | 0 | test_strata_env.py |
| 0.45 | 0 | test_jsonl_readers.py |
| 0.45 | 0 | test_hook_messages_lp.py |
| 0.45 | 0 | test_report_marks_steps.py |
| 0.45 | 0 | test_dev_sh_gate_lists.py |
| 0.45 | 0 | test_plan_testcmd_probe.py |
| 0.45 | 0 | test_metrics_lines.py |
| 0.45 | 0 | test_backlog_gh_probe.py |
| 0.44 | 0 | test_plan_testline_rules.py |
| 0.44 | 0 | test_limits_env.py |
| 0.44 | 0 | test_requests_take.py |
| 0.44 | 0 | test_findroot.py |
| 0.44 | 0 | test_check_bakeoff_result.py |
| 0.44 | 0 | test_plan_check_fix.py |
| 0.44 | 0 | test_doc_size.py |
| 0.44 | 0 | test_scope_record.py |
| 0.44 | 0 | test_docfix_step.py |
| 0.44 | 0 | test_providers_router.py |
| 0.44 | 0 | test_pipeline_auto.py |
| 0.44 | 0 | test_gitx.py |
| 0.43 | 0 | test_rare_rules_release.py |
| 0.43 | 0 | test_plan_check_cleanup.py |
| 0.43 | 0 | test_acceptance_path_only.py |
| 0.43 | 0 | test_context_eval.py |
| 0.43 | 0 | test_audit_context_is_test.py |
| 0.43 | 0 | test_askmodel.py |
| 0.43 | 0 | test_feature_retro_lsp_health.py |
| 0.43 | 0 | test_plan_check_venv.py |
| 0.43 | 0 | test_plan_review_rerun.py |
| 0.43 | 1 | test_ruff_rule_plr_shape.py |
| 0.43 | 0 | test_plan_check_feat_title.py |
| 0.43 | 0 | test_worktree_merge.py |
| 0.43 | 0 | test_readme_profiles.py |
| 0.43 | 0 | test_plan_check_pins.py |
| 0.43 | 0 | test_plan_dryrun.py |
| 0.43 | 0 | test_plan_docs_counts.py |
| 0.43 | 0 | test_plan_entry_paths.py |
| 0.42 | 0 | test_plan_wiring.py |
| 0.42 | 0 | test_blocked_retry_hint.py |
| 0.42 | 0 | test_gate_paths_own_id.py |
| 0.42 | 0 | test_generated.py |
| 0.42 | 0 | test_configuration_each.py |
| 0.42 | 0 | test_backlog_retro.py |
| 0.42 | 1 | test_ruff_baseline_plr2004.py |
| 0.42 | 0 | test_limit_wait.py |
| 0.42 | 0 | test_plan_research_hint.py |
| 0.42 | 0 | test_plan_regex_clause.py |
| 0.42 | 0 | test_vibe_shell_keywords.py |
| 0.42 | 0 | test_plan_review.py |
| 0.42 | 0 | test_retro_numbers_golden.py |
| 0.41 | 0 | test_search_literals.py |
| 0.41 | 0 | test_ptest_merge_only.py |
| 0.41 | 0 | test_default_dir.py |
| 0.41 | 0 | test_local_paths.py |
| 0.41 | 0 | test_notice_once.py |
| 0.41 | 0 | test_plan_check_test_refs.py |
| 0.41 | 0 | test_plan_affected_missing.py |
| 0.41 | 0 | test_plan_research.py |
| 0.41 | 0 | test_cmd_guard.py |
| 0.41 | 0 | test_escalation_gate_gaps.py |
| 0.41 | 0 | test_cmd_guard_parse.py |
| 0.41 | 0 | test_dev_sync_guard.py |
| 0.41 | 0 | test_pr_body_reviewer_text.py |
| 0.41 | 0 | test_fixer_report.py |
| 0.41 | 0 | test_plan_done_generated.py |
| 0.41 | 0 | test_task_field_readers.py |
| 0.41 | 0 | test_hook_messages_cmd.py |
| 0.4 | 0 | test_community_files.py |
| 0.4 | 0 | test_clean_code_items.py |
| 0.4 | 0 | test_plan_openapi_pin.py |
| 0.4 | 0 | test_retro_nav_share.py |
| 0.4 | 0 | test_run_summary.py |
| 0.4 | 0 | test_plan_inputs_tracked.py |
| 0.4 | 0 | test_routing_log.py |
| 0.4 | 1 | test_ruff_baseline_n.py |
| 0.4 | 0 | test_fixer_extra_attempt.py |
| 0.39 | 0 | test_no_tracked_memory.py |
| 0.39 | 0 | test_tuning_config.py |
| 0.39 | 0 | test_no_pipeline_literals.py |
| 0.39 | 0 | test_extra_tools_has.py |
| 0.39 | 0 | test_run.py |
| 0.39 | 0 | test_backlog_drive.py |
| 0.39 | 0 | test_plan_check_doc_links.py |
| 0.39 | 0 | test_public_words_rules.py |
| 0.39 | 0 | test_prepare_release.py |
| 0.39 | 0 | test_backlog_clear_7_gates.py |
| 0.38 | 0 | test_plan_bare_copy.py |
| 0.38 | 0 | test_vibe_confine_kata_refusals.py |
| 0.38 | 0 | test_backlog_guard.py |
| 0.38 | 0 | test_plan_hook_site.py |
| 0.38 | 0 | test_tool_probe.py |
| 0.38 | 0 | test_tool_probe_needed.py |
| 0.38 | 0 | test_denial_log.py |
| 0.38 | 0 | test_plan_reply_stubs.py |
| 0.38 | 0 | test_pr_findings.py |
| 0.38 | 0 | test_pipeline_auto_fixer.py |
| 0.37 | 0 | test_text_arg.py |
| 0.37 | 0 | test_graph_legacy.py |
| 0.37 | 0 | test_plan_parallel_action.py |
| 0.37 | 0 | test_agent_docs_rule.py |
| 0.37 | 0 | test_plan_marker_select.py |
| 0.37 | 0 | test_pipeline_src.py |
| 0.37 | 0 | test_sync_pycache.py |
| 0.37 | 0 | test_lead_cost_whole.py |
| 0.37 | 0 | test_reviewer_verdict_word.py |
| 0.36 | 0 | test_stage_name_sync.py |
| 0.36 | 0 | test_driver_restart.py |
| 0.36 | 0 | test_swallow_search_ask.py |
| 0.36 | 0 | test_retro_denials.py |
| 0.36 | 0 | test_common_args.py |
| 0.36 | 0 | test_plan_check_affected_pins.py |
| 0.36 | 0 | test_plan_done_counts.py |
| 0.36 | 0 | test_empty_tests.py |
| 0.36 | 0 | test_plan_edit_done.py |
| 0.36 | 0 | test_agent_rules_later.py |
| 0.36 | 0 | test_plan_open_edit.py |
| 0.35 | 0 | test_no_timing_skips.py |
| 0.35 | 0 | test_plan_gate_cmd.py |
| 0.35 | 0 | test_script_recover.py |
| 0.35 | 0 | test_classify.py |
| 0.35 | 0 | test_lp_usage.py |
| 0.35 | 0 | test_escalation_docs.py |
| 0.35 | 0 | test_workflow_pins.py |
| 0.35 | 0 | test_skipped_cite.py |
| 0.34 | 0 | test_failing_ids.py |
| 0.34 | 0 | test_retro_numbers_more.py |
| 0.34 | 0 | test_plan_testrun_creates.py |
| 0.34 | 0 | test_ptest_shuffle.py |
| 0.34 | 0 | test_ci_clean.py |
| 0.34 | 0 | test_final_check_tail.py |
| 0.34 | 0 | test_task_covers_facts.py |
| 0.34 | 0 | test_guidelines.py |
| 0.34 | 0 | test_affected_tests.py |
| 0.34 | 0 | test_ask_detail_lines.py |
| 0.34 | 0 | test_fixer_metrics.py |
| 0.34 | 0 | test_hook_commands.py |
| 0.34 | 0 | test_plan_check_closure.py |
| 0.34 | 0 | test_vibe_report_and_hints.py |
| 0.34 | 0 | test_pyproject_ruff_rules.py |
| 0.34 | 0 | test_retro_wave_kind.py |
| 0.34 | 0 | test_guideline_db_isolation.py |
| 0.33 | 0 | test_public_words_baseline.py |
| 0.33 | 0 | test_cmd_guard_sed.py |
| 0.33 | 0 | test_starter_tools.py |
| 0.33 | 0 | test_scopeguard.py |
| 0.33 | 0 | test_backlog_checks.py |
| 0.33 | 0 | test_release_cfg.py |
| 0.33 | 1 | test_ruff_rule_era001.py |
| 0.33 | 0 | test_plan_check_levels.py |
| 0.33 | 0 | test_pr_findings_settings.py |
| 0.33 | 0 | test_plan_gap_keys.py |
| 0.33 | 0 | test_retro_numbers.py |
| 0.33 | 0 | test_incidents.py |
| 0.33 | 0 | test_verdict_escalate_zero.py |
| 0.33 | 0 | test_runbook_practices.py |
| 0.33 | 0 | test_plan_files_qrun.py |
| 0.33 | 0 | test_pr_base_pages.py |
| 0.33 | 0 | test_vibe_readonly_forms.py |
| 0.32 | 0 | test_agent_fixer.py |
| 0.32 | 0 | test_task_line_format.py |
| 0.32 | 0 | test_cmd_guard_tailpipe.py |
| 0.32 | 0 | test_host_agents_render.py |
| 0.32 | 0 | test_backlog_queue.py |
| 0.32 | 0 | test_est_tokens.py |
| 0.32 | 0 | test_plan_done_exist.py |
| 0.32 | 0 | test_blocked_feature_copy.py |
| 0.32 | 0 | test_task_text.py |
| 0.32 | 0 | test_prompt_gap_rules.py |
| 0.32 | 0 | test_retro_lessons_check.py |
| 0.32 | 0 | test_agent_rules_later41.py |
| 0.32 | 0 | test_ruff_rule_c901.py |
| 0.32 | 0 | test_plan_test_autofix.py |
| 0.32 | 0 | test_testrun_uall.py |
| 0.32 | 0 | test_gitx_added_lines.py |
| 0.32 | 0 | test_gate_time_config.py |
| 0.32 | 0 | test_typing_g2.py |
| 0.32 | 0 | test_agent_rules.py |
| 0.32 | 0 | test_skip_rule_docs.py |
| 0.32 | 0 | test_util_swallowed.py |
| 0.32 | 0 | test_backlog_config.py |
| 0.32 | 0 | test_qualityrun_matches.py |
| 0.32 | 0 | test_report_marks.py |
| 0.31 | 0 | test_plan_ignored_paths.py |
| 0.31 | 0 | test_load_map.py |
| 0.31 | 0 | test_entrypoint_root_home.py |
| 0.31 | 0 | test_parse_remote.py |
| 0.31 | 0 | test_strip_qrun_prefix.py |
| 0.31 | 0 | test_vibe_redirect_var.py |
| 0.31 | 0 | test_fixer_hook.py |
| 0.31 | 0 | test_backlog_finish.py |
| 0.31 | 0 | test_release_files.py |
| 0.31 | 0 | test_research_kind.py |
| 0.31 | 0 | test_firewall_start.py |
| 0.31 | 0 | test_fixer_config.py |
| 0.31 | 0 | test_prices.py |
| 0.31 | 0 | test_cmd_guard_msgs.py |
| 0.31 | 0 | test_empty_tests_imported.py |
| 0.3 | 0 | test_block_causes.py |
| 0.3 | 0 | test_plan_review_ui_input.py |
| 0.3 | 0 | test_heredoc_pins.py |
| 0.3 | 0 | test_cmd_guard_busyloop.py |
| 0.3 | 0 | test_plan_files.py |
| 0.3 | 1 | test_ruff_rule_ret.py |
| 0.3 | 0 | test_pr_checkruns.py |
| 0.3 | 0 | test_no_namespace.py |
| 0.29 | 0 | test_lint_tools.py |
| 0.29 | 0 | test_entry.py |
| 0.29 | 0 | test_gate_artifacts_retention.py |
| 0.29 | 0 | test_backlog_message.py |
| 0.29 | 0 | test_consumer_files.py |
| 0.29 | 0 | test_pr_findings_brief.py |
| 0.29 | 0 | test_variant_rules.py |
| 0.29 | 0 | test_configuration_openapi_pin.py |
| 0.29 | 0 | test_limits.py |
| 0.29 | 0 | test_gitignore_secrets.py |
| 0.29 | 0 | test_lp_share_known_file.py |
| 0.28 | 0 | test_backlog_batch.py |
| 0.28 | 0 | test_briefs_agent_files.py |
| 0.28 | 0 | test_cite_check.py |
| 0.28 | 0 | test_vibe_command_word.py |
| 0.28 | 0 | test_baseline_diff.py |
| 0.28 | 0 | test_honest_numbers_docs.py |
| 0.28 | 0 | test_swallow_scan.py |
| 0.28 | 0 | test_cite_named.py |
| 0.28 | 0 | test_jq_note.py |
| 0.28 | 0 | test_readme_sections.py |
| 0.28 | 0 | test_plan_reviewer_rules.py |
| 0.27 | 0 | test_readme_safety.py |
| 0.27 | 0 | test_model_guard.py |
| 0.27 | 0 | test_dev_cwd_notes.py |
| 0.27 | 0 | test_image_files.py |
| 0.27 | 0 | test_release_template.py |
| 0.26 | 0 | test_claude_md_sync.py |
| 0.26 | 1 | test_ruff_rule_a.py |
| 0.26 | 1 | test_ruff_rule_perf.py |
| 0.26 | 0 | test_constants_sweep.py |
| 0.26 | 0 | test_readme_options.py |
| 0.25 | 0 | test_inventory_candidates.py |
| 0.25 | 0 | test_agent_shared_project.py |
| 0.24 | 0 | test_agent_rules_later30.py |
| 0.24 | 0 | test_webtest_report.py |
| 0.24 | 0 | test_lead_context_dir.py |
| 0.24 | 0 | test_agent_frontmatter.py |
| 0.24 | 0 | test_safeshell_characterization.py |
| 0.24 | 0 | test_testrun_split.py |
| 0.23 | 0 | test_fixer_missed_stops.py |
| 0.23 | 0 | test_image_pins.py |
| 0.23 | 0 | test_no_raw_git.py |
| 0.22 | 0 | test_agent_rules_text.py |
| 0.22 | 0 | test_ui_inventory_check.py |
| 0.22 | 0 | test_plan_review_settings.py |
| 0.22 | 0 | test_shellwords.py |
| 0.22 | 0 | test_reviewer_mutation_rule.py |
| 0.22 | 0 | test_plan_check_names.py |
| 0.22 | 0 | test_docs_links.py |
| 0.22 | 0 | test_architect_pr_type.py |
| 0.22 | 0 | test_escalation_no_routing.py |
| 0.21 | 1 | test_ptest_cov.py |
| 0.21 | 0 | test_ui_process_docs.py |
