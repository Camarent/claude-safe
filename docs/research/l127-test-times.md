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

The table is in [l127-test-times.tsv](l127-test-times.tsv) (tab-separated; columns: seconds, returncode, file).

## After run (same method, on the task commits)

- Command: the command of the Method section, unchanged except for the script's first lines: `os.environ["PIPELINE_TEST_WORKERS"]="2"` is set before `import ptest`, so `--jobs` resolves to 2 as in the before run. The output went to the scratchpad by absolute path (the worktree has no `.work` folder).
- Jobs: 2 (the same as before). CPU count: 8 (the same machine).
- Commit: `d6a17951` (the job branch head when timed; this report's commit comes after).
- Load: one run only, no repeat. A first try with `PIPELINE_TEST_WORKERS` unset resolved to 8 jobs (wall 245.5 s, 1041 files); discarded, because the job count differs from the before run.
- Total wall time: before 508.9 s, after 402.4 s. Sum of per-file seconds: before 993.1 s, after 789.98 s.
- Same set: the 1018 files in both runs. Sum before 993.1 s, after 773.7 s. The 23 files added in this phase are listed apart below.
- Exit codes: 24 files returned non-zero before, 21 after. Seconds are kept for all of them.
- Changed test files: 200 `test_*.py` files modified since the base, all in both runs. 25 of them ran slower after; they are written as measured. Changed helpers (`conftest.py`, `orch_harness.py`, `support/*.py`) have no row of their own; their effect is inside the file times.

### Changed files, before and after

| file | before s | after s | change s | rc before/after |
|---|---:|---:|---:|---|
| test_agent_docs_rule.py | 0.37 | 0.31 | -0.06 | 0/0 |
| test_agent_rules.py | 0.32 | 0.38 | +0.06 | 0/0 |
| test_ask_code_query.py | 0.71 | 0.42 | -0.29 | 0/0 |
| test_ask_tail_escape.py | 0.54 | 0.31 | -0.23 | 0/0 |
| test_audit_archive.py | 0.59 | 0.54 | -0.05 | 0/0 |
| test_audit_brief_scope.py | 1.12 | 0.85 | -0.27 | 0/0 |
| test_audit_diff_range.py | 0.58 | 0.57 | -0.01 | 0/0 |
| test_audit_escalate.py | 0.77 | 0.82 | +0.05 | 0/0 |
| test_audit_freshness.py | 0.54 | 0.49 | -0.05 | 0/0 |
| test_audit_parallel.py | 0.62 | 0.65 | +0.03 | 0/0 |
| test_audit_run.py | 0.52 | 0.39 | -0.13 | 0/0 |
| test_audit_sec_alerts.py | 0.52 | 0.53 | +0.01 | 0/0 |
| test_backlog_drive.py | 0.39 | 0.43 | +0.04 | 0/0 |
| test_backlog_message.py | 0.29 | 0.29 | +0.00 | 0/0 |
| test_backlog_wake.py | 0.78 | 0.78 | +0.00 | 0/0 |
| test_blocked_notice.py | 1.03 | 0.72 | -0.31 | 0/0 |
| test_changelog_text.py | 0.50 | 0.37 | -0.13 | 0/0 |
| test_ci_poll.py | 0.48 | 0.42 | -0.06 | 0/0 |
| test_ci_poll_wait.py | 0.49 | 0.43 | -0.06 | 0/0 |
| test_cli_orch.py | 0.73 | 0.60 | -0.13 | 0/0 |
| test_cli_wave.py | 0.75 | 0.58 | -0.17 | 0/0 |
| test_consumer_files.py | 0.29 | 0.26 | -0.03 | 0/0 |
| test_depends.py | 2.08 | 1.30 | -0.78 | 0/0 |
| test_dev_sh_sync.py | 0.53 | 0.39 | -0.14 | 0/0 |
| test_docfix_step.py | 0.44 | 0.42 | -0.02 | 0/0 |
| test_driver_edges.py | 1.24 | 1.00 | -0.24 | 0/0 |
| test_driver_reexec.py | 0.82 | 0.78 | -0.04 | 0/0 |
| test_driver_test_workers.py | 0.69 | 0.54 | -0.15 | 0/0 |
| test_empty_dev_end.py | 0.90 | 0.45 | -0.45 | 0/0 |
| test_empty_tests_imported.py | 0.31 | 0.26 | -0.05 | 0/0 |
| test_entry_max_waves_alias.py | 0.99 | 0.88 | -0.11 | 0/0 |
| test_escalation_gate_input.py | 0.54 | 0.46 | -0.08 | 0/0 |
| test_event_cause_history.py | 0.51 | 0.48 | -0.03 | 0/0 |
| test_event_cause_steps.py | 0.54 | 0.46 | -0.08 | 0/0 |
| test_event_links.py | 0.58 | 0.90 | +0.32 | 0/0 |
| test_event_links_steps.py | 0.55 | 0.50 | -0.05 | 0/0 |
| test_feature.py | 2.58 | 2.11 | -0.47 | 0/0 |
| test_final_check.py | 1.73 | 1.59 | -0.14 | 0/0 |
| test_finaltest_flaky.py | 1.26 | 1.65 | +0.39 | 0/0 |
| test_findings_block.py | 1.04 | 0.60 | -0.44 | 0/0 |
| test_fix_plan_cite_rule.py | 0.63 | 0.54 | -0.09 | 0/0 |
| test_fix_stale.py | 0.77 | 0.55 | -0.22 | 0/0 |
| test_fixer_extra_attempt.py | 0.40 | 0.37 | -0.03 | 0/0 |
| test_fixer_hook.py | 0.31 | 0.36 | +0.05 | 0/0 |
| test_fixer_launch.py | 2.41 | 1.63 | -0.78 | 0/0 |
| test_fixer_report.py | 0.41 | 0.37 | -0.04 | 0/0 |
| test_fixer_retry_reset.py | 0.50 | 0.41 | -0.09 | 0/0 |
| test_fixer_retry_write.py | 0.73 | 0.76 | +0.03 | 0/0 |
| test_foreign_repo.py | 127.47 | 94.02 | -33.45 | 1/1 |
| test_gate_ci_path.py | 0.52 | 0.47 | -0.05 | 0/0 |
| test_gate_record.py | 0.64 | 0.61 | -0.03 | 0/0 |
| test_gate_run_tmpdir.py | 0.55 | 0.46 | -0.09 | 0/0 |
| test_gate_veto_marker.py | 0.55 | 0.59 | +0.04 | 0/0 |
| test_gate_workers.py | 0.59 | 0.39 | -0.20 | 0/0 |
| test_git_paths.py | 0.46 | 0.39 | -0.07 | 0/0 |
| test_graph_landing_cutoff.py | 0.63 | 0.56 | -0.07 | 0/0 |
| test_graph_merge_batches.py | 0.68 | 0.54 | -0.14 | 0/0 |
| test_keep_reason_gate.py | 0.77 | 0.82 | +0.05 | 0/0 |
| test_leads_for_runs.py | 0.54 | 0.64 | +0.10 | 0/0 |
| test_ledger.py | 0.54 | 0.43 | -0.11 | 0/0 |
| test_lint_config.py | 0.54 | 0.31 | -0.23 | 0/0 |
| test_literals_settings.py | 0.59 | 0.53 | -0.06 | 0/0 |
| test_live_log.py | 3.22 | 2.81 | -0.41 | 0/0 |
| test_load_map.py | 0.31 | 0.25 | -0.06 | 0/0 |
| test_local_merge.py | 2.13 | 1.68 | -0.45 | 0/0 |
| test_local_model_fallback_gaps.py | 0.82 | 0.79 | -0.03 | 0/0 |
| test_lsp_pool.py | 2.18 | 1.70 | -0.48 | 0/0 |
| test_main_restore.py | 1.62 | 0.58 | -1.04 | 0/0 |
| test_merge_dedup.py | 0.87 | 0.66 | -0.21 | 0/0 |
| test_merge_final_units.py | 0.81 | 0.67 | -0.14 | 0/0 |
| test_merge_wave.py | 5.08 | 5.26 | +0.18 | 0/0 |
| test_merge_wave_close.py | 1.35 | 1.43 | +0.08 | 0/0 |
| test_module_shape.py | 1.16 | 1.03 | -0.13 | 1/0 |
| test_nit_tier.py | 0.94 | 0.51 | -0.43 | 0/0 |
| test_nits_store.py | 0.73 | 0.71 | -0.02 | 0/0 |
| test_no_fix_webtest.py | 0.83 | 0.61 | -0.22 | 0/0 |
| test_no_pipeline_literals.py | 0.39 | 0.35 | -0.04 | 0/0 |
| test_no_task_waves.py | 1.53 | 1.23 | -0.30 | 1/0 |
| test_orch.py | 3.14 | 2.04 | -1.10 | 0/0 |
| test_orch_report_override.py | 0.57 | 0.58 | +0.01 | 0/0 |
| test_phase_audit.py | 0.92 | 0.84 | -0.08 | 0/0 |
| test_phase_context_local_down.py | 0.67 | 0.53 | -0.14 | 0/0 |
| test_phases.py | 0.56 | 0.47 | -0.09 | 0/0 |
| test_pipeline_json_paths.py | 0.55 | 0.34 | -0.21 | 0/0 |
| test_plan_batch.py | 1.19 | 0.87 | -0.32 | 0/0 |
| test_plan_commands.py | 0.69 | 0.45 | -0.24 | 0/0 |
| test_plan_context.py | 0.61 | 0.53 | -0.08 | 0/0 |
| test_plan_error_review.py | 0.55 | 0.60 | +0.05 | 0/0 |
| test_plan_hub_chain.py | 0.65 | 0.30 | -0.35 | 0/0 |
| test_plan_lint.py | 0.55 | 0.40 | -0.15 | 0/0 |
| test_plan_marker_select.py | 0.37 | 0.32 | -0.05 | 0/0 |
| test_plan_start_gate.py | 0.79 | 0.70 | -0.09 | 0/0 |
| test_plan_testcmd.py | 0.59 | 0.52 | -0.07 | 0/0 |
| test_plan_testrun_setup.py | 1.20 | 0.85 | -0.35 | 0/0 |
| test_pr_checks_stuck_pending.py | 0.45 | 0.37 | -0.08 | 0/0 |
| test_pr_ci_fallback.py | 0.47 | 0.38 | -0.09 | 0/0 |
| test_pr_ci_log_tail.py | 0.57 | 0.39 | -0.18 | 0/0 |
| test_pr_conflict_and_read_retry.py | 0.55 | 0.43 | -0.12 | 0/0 |
| test_pr_dep_fix.py | 0.79 | 0.64 | -0.15 | 0/0 |
| test_pr_gates_repeat.py | 0.66 | 0.60 | -0.06 | 0/0 |
| test_pr_land_no_cs_spawn.py | 2.21 | 0.74 | -1.47 | 0/0 |
| test_pr_merge_recheck.py | 0.53 | 0.45 | -0.08 | 0/0 |
| test_pr_ops_branches.py | 1.59 | 0.55 | -1.04 | 0/0 |
| test_pr_ops_check_runs.py | 0.53 | 0.40 | -0.13 | 0/0 |
| test_pr_ops_ci_unavailable.py | 0.59 | 0.54 | -0.05 | 0/0 |
| test_pr_ops_names.py | 0.99 | 0.48 | -0.51 | 0/0 |
| test_pr_ready_findings.py | 0.54 | 0.49 | -0.05 | 0/0 |
| test_pr_ready_gates.py | 0.74 | 0.48 | -0.26 | 0/0 |
| test_pr_ready_head.py | 0.53 | 0.48 | -0.05 | 0/0 |
| test_pr_ready_parallel.py | 0.55 | 0.44 | -0.11 | 0/0 |
| test_pr_steps.py | 1.96 | 1.83 | -0.13 | 0/0 |
| test_pr_units.py | 0.58 | 0.49 | -0.09 | 0/0 |
| test_prereview.py | 0.83 | 0.68 | -0.15 | 0/0 |
| test_prereview_fixes.py | 0.61 | 0.48 | -0.13 | 0/0 |
| test_provider_vibe.py | 2.32 | 1.96 | -0.36 | 0/0 |
| test_pyproject_ruff_rules.py | 0.34 | 0.22 | -0.12 | 0/0 |
| test_qrun.py | 2.41 | 2.28 | -0.13 | 0/0 |
| test_qrun_postgres.py | 6.02 | 4.77 | -1.25 | 0/0 |
| test_quickstart.py | 0.71 | 0.53 | -0.18 | 1/1 |
| test_related_files.py | 0.55 | 0.44 | -0.11 | 0/0 |
| test_release_branch.py | 6.21 | 3.70 | -2.51 | 0/0 |
| test_release_bump_recompute.py | 0.61 | 0.57 | -0.04 | 0/0 |
| test_release_files.py | 0.31 | 0.28 | -0.03 | 0/0 |
| test_release_head_files.py | 0.73 | 0.55 | -0.18 | 0/0 |
| test_release_notes.py | 0.80 | 0.63 | -0.17 | 0/0 |
| test_release_selfcfg.py | 0.52 | 0.32 | -0.20 | 0/0 |
| test_release_steps.py | 3.72 | 3.29 | -0.43 | 0/0 |
| test_release_template.py | 0.27 | 0.25 | -0.02 | 0/0 |
| test_release_template_keys.py | 0.72 | 0.54 | -0.18 | 0/0 |
| test_remit_split.py | 0.58 | 0.34 | -0.24 | 0/0 |
| test_report_marks_briefs.py | 0.74 | 0.50 | -0.24 | 0/0 |
| test_report_marks_steps.py | 0.45 | 0.47 | +0.02 | 0/0 |
| test_report_only_fix_round.py | 1.08 | 0.61 | -0.47 | 0/0 |
| test_report_preflight.py | 0.63 | 0.53 | -0.10 | 0/0 |
| test_republish_recipe.py | 0.49 | 0.41 | -0.08 | 0/0 |
| test_resume_wave_logs.py | 1.93 | 1.53 | -0.40 | 0/0 |
| test_retro_numbers_golden.py | 0.42 | 0.36 | -0.06 | 0/0 |
| test_retry_addendum.py | 2.58 | 1.09 | -1.49 | 0/0 |
| test_retry_blocked_check.py | 0.95 | 0.78 | -0.17 | 0/0 |
| test_retry_conflict.py | 1.26 | 0.72 | -0.54 | 0/0 |
| test_retry_conflict_no_dev.py | 0.90 | 0.76 | -0.14 | 0/0 |
| test_retry_from_review_clears.py | 0.78 | 0.59 | -0.19 | 0/0 |
| test_retry_note_limit.py | 0.61 | 0.54 | -0.07 | 0/0 |
| test_retry_note_lint.py | 0.54 | 0.45 | -0.09 | 0/0 |
| test_retry_pick_conflict.py | 1.57 | 2.50 | +0.93 | 0/0 |
| test_retry_prereq_warning.py | 0.64 | 0.62 | -0.02 | 0/0 |
| test_retry_rebase_block.py | 0.92 | 0.91 | -0.01 | 0/0 |
| test_retry_refresh.py | 4.32 | 1.11 | -3.21 | 0/0 |
| test_retry_task_edit.py | 0.68 | 0.69 | +0.01 | 0/0 |
| test_retry_verify.py | 0.67 | 0.54 | -0.13 | 0/0 |
| test_review_reset.py | 4.19 | 2.61 | -1.58 | 0/0 |
| test_routing_log_cost.py | 0.58 | 0.32 | -0.26 | 0/0 |
| test_routing_log_opus.py | 0.82 | 0.73 | -0.09 | 0/0 |
| test_ruff_baseline_n.py | 0.40 | 0.24 | -0.16 | 1/1 |
| test_ruff_baseline_plr0911.py | 0.45 | 0.30 | -0.15 | 1/1 |
| test_ruff_baseline_plr0913.py | 0.59 | 0.30 | -0.29 | 1/1 |
| test_ruff_baseline_plr2004.py | 0.42 | 0.26 | -0.16 | 1/1 |
| test_scope_list.py | 0.72 | 0.80 | +0.08 | 0/0 |
| test_scope_record.py | 0.44 | 0.38 | -0.06 | 0/0 |
| test_scope_step.py | 0.92 | 0.73 | -0.19 | 0/0 |
| test_settings_template.py | 0.60 | 0.20 | -0.40 | 0/0 |
| test_skipped_prereview_round.py | 0.83 | 0.51 | -0.32 | 0/0 |
| test_slot_scheduler.py | 0.61 | 0.61 | +0.00 | 0/0 |
| test_small_batch_audit.py | 1.54 | 1.37 | -0.17 | 0/0 |
| test_spec_conflict.py | 1.01 | 0.55 | -0.46 | 0/0 |
| test_step_kind_readers.py | 0.52 | 0.51 | -0.01 | 0/0 |
| test_step_state_parity.py | 0.90 | 0.45 | -0.45 | 0/0 |
| test_steps_core.py | 0.52 | 0.56 | +0.04 | 0/0 |
| test_steps_names.py | 1.38 | 1.02 | -0.36 | 0/0 |
| test_suite_hygiene.py | 1.24 | 1.18 | -0.06 | 0/0 |
| test_swallow_audit.py | 0.86 | 0.51 | -0.35 | 0/0 |
| test_swallow_localmodel_a.py | 0.49 | 0.40 | -0.09 | 0/0 |
| test_sync_prune.py | 3.87 | 1.90 | -1.97 | 0/0 |
| test_task_gates.py | 0.86 | 0.99 | +0.13 | 0/0 |
| test_tasks_file_depends.py | 0.67 | 0.30 | -0.37 | 0/0 |
| test_testrun.py | 4.22 | 4.01 | -0.21 | 0/0 |
| test_testrun_uall.py | 0.32 | 0.30 | -0.02 | 0/0 |
| test_typing_groups.py | 0.46 | 0.25 | -0.21 | 0/0 |
| test_ui_shots_steps.py | 1.98 | 1.88 | -0.10 | 0/0 |
| test_util_jsonl.py | 0.55 | 0.29 | -0.26 | 0/0 |
| test_variant_rules.py | 0.29 | 0.19 | -0.10 | 0/0 |
| test_vibe_blocked_report.py | 0.67 | 0.55 | -0.12 | 0/0 |
| test_vibe_guard.py | 0.61 | 0.61 | +0.00 | 0/0 |
| test_vibe_prompt.py | 0.47 | 0.38 | -0.09 | 0/0 |
| test_warm_index.py | 0.85 | 0.63 | -0.22 | 1/1 |
| test_wave.py | 2.84 | 2.72 | -0.12 | 0/0 |
| test_wave_preflight.py | 0.85 | 0.71 | -0.14 | 0/0 |
| test_wave_resume_merged_pr.py | 0.73 | 0.71 | -0.02 | 0/0 |
| test_wave_run_no_tasks.py | 1.33 | 0.73 | -0.60 | 0/0 |
| test_web_check_skip.py | 0.59 | 0.62 | +0.03 | 0/0 |
| test_worktree.py | 0.73 | 0.38 | -0.35 | 0/0 |
| test_worktree_check.py | 0.95 | 1.21 | +0.26 | 0/0 |
| test_worktree_manifest.py | 0.50 | 0.41 | -0.09 | 0/0 |
| test_worktree_merge.py | 0.43 | 0.41 | -0.02 | 0/0 |
| test_worktree_merge_partial.py | 0.78 | 0.76 | -0.02 | 0/0 |
| test_worktree_names.py | 0.55 | 0.34 | -0.21 | 0/0 |
| test_worktree_refresh_applied.py | 0.58 | 0.47 | -0.11 | 0/0 |
| test_worktree_subject.py | 0.57 | 0.31 | -0.26 | 0/0 |
| test_wt.py | 3.31 | 3.44 | +0.13 | 0/0 |
| test_wt_merge_lock.py | 1.07 | 0.61 | -0.46 | 0/0 |

### Added in this phase (after only)

| file | after s | rc |
|---|---:|---|
| test_blocked_report_depends.py | 0.88 | 0 |
| test_configuration_values.py | 0.48 | 0 |
| test_driver_long_runs.py | 0.82 | 0 |
| test_first3_review.py | 0.69 | 0 |
| test_gate_wait_log.py | 0.25 | 0 |
| test_gitrepo_template.py | 0.28 | 0 |
| test_lead_step.py | 0.63 | 0 |
| test_loop_speed_fixes.py | 0.41 | 0 |
| test_merge_wave_ci_drift.py | 1.70 | 0 |
| test_overload_wait.py | 1.80 | 0 |
| test_plan_chain_advice.py | 0.28 | 0 |
| test_plan_no_change.py | 0.63 | 0 |
| test_plan_run_brief_live.py | 0.64 | 0 |
| test_plan_task_full_gate.py | 0.45 | 0 |
| test_plan_task_stage_checks.py | 1.48 | 0 |
| test_pr_base_landed.py | 0.35 | 0 |
| test_retro_shared_files.py | 0.37 | 0 |
| test_retro_vibe_failures.py | 0.64 | 0 |
| test_retry_rebase_resolve.py | 1.89 | 0 |
| test_shared_lists.py | 0.56 | 0 |
| test_step_state_task_state.py | 0.32 | 0 |
| test_worktree_dirty_cap.py | 0.44 | 0 |
| test_worktree_nested_depth.py | 0.31 | 0 |


### Coverage after the timed run

- Command: `scripts/dev.sh cov` (the check script's coverage subcommand), once, inside `cs-qrun`, after the timed run. Result: 1041 files, 0 failed, 460.9 s; exit 0.
- Branch coverage total: 96% (`TOTAL` row: 42742 statements, 1499 missed, 13558 branches, 758 partial). The audit floor `fail_under` in `pyproject.toml` is 90 percent; the total is above it, so no file lost coverage below the floor.
- One coverage data shard was dropped as unreadable during the report (`ptest` reports it by name in the run output); the total above is the report without it.

## Check of group (a), 2026-12-30

Each file of group (a) was read again. Run: `scripts/dev.sh test` with the files alone.

| file | time (s) | what it starts | direct call possible |
|---|---|---|---|
| test_sync_compare.py | 10.2 | the sync shell script, once per test | no: the script is the code under test |
| test_wt.py | 5.1 | git, on the repos it builds | no |
| test_testrun.py | 4.4 | git; 3.1 s is one test that waits for a real time limit of 3 s | no: a shorter limit makes that test fail on a busy host |
| test_release_steps.py | 4.2 | git, on the repos it builds | no |
| test_install_claude_config.py | 3.2 | the install shell script, once per test | no: the script is the code under test |
| test_plan_derive.py | below 3.2 | git, on the repo it builds | no |
| test_orch.py | below 3.2 | `orch.py` once, 0.1 s | it stays: it is the program run of that entry script |

Result: no file of the group starts a pipeline program where a direct call would do, so there is nothing left to change.
