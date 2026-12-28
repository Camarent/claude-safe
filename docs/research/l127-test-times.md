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
