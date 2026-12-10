# Batch 15 verdicts

| path | verdict | reason | tests-checked |
| --- | --- | --- | --- |
| agent-pipeline/tools/tests/test_split_phases.py | keep | re-export pin and split-size pin; behaviour tests assert real helper output | 15 (export pins hasattr-only; mut renamed def final_phases in pipeline/phases.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_split_plan_check.py | keep | re-export identity, module size and pinned phase-size text; tmp via tracked_mkdtemp | 16 |
| agent-pipeline/tools/tests/test_split_plan_check_task.py | keep | identity and export pins plus fixture behaviour on affected-pin group; tmp via tracked_mkdtemp | 7 (export pins hasattr-only; mut renamed def _lint in pipeline/plan_check_task.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_split_plan_context.py | keep | export and identity pins of the moved localmodel group; line-limit pin | 4 (export pins hasattr-only; mut aliased all_recall import in localmodel/plan_context.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_split_plan_files.py | keep | export pins plus phase, task-text and graph fixtures; TemporaryDirectory with addCleanup | 8 (export pin hasattr-only; mut renamed def section_body in pipeline/plan_files.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_split_plan_rules.py | keep | export pin plus behaviour fixtures for moved rule groups; TemporaryDirectory with addCleanup | 9 (export pin hasattr-only; mut aliased main_checkout_problems import in pipeline/plan_rules.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_split_pr_ops.py | keep | __all__ and export pins; gate helper outputs pinned; squash checks mock only pr_base._run return value | 18 (export pins hasattr-only; mut aliased GIT_SAFE_ENV import in pipeline/pr_ops.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_split_qrun.py | keep | export pins plus identity and summary, ruff and excerpt outputs pinned on fixtures | 7 (export pin hasattr-only; mut aliased summary import in qrun.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_split_review_guard.py | keep | identity pin of moved guard group plus git and redirect verdicts on real calls | 2 |
| agent-pipeline/tools/tests/test_split_snapshots.py | keep | dry-run step lists per case and brief section heads on real project fixtures; cleanup via addCleanup | 2 |
| agent-pipeline/tools/tests/test_split_retro_numbers.py | keep | export and module-size pins plus output pins (role ratios, block class, rounds, gate summary) on fixtures; tempfile in with-block | 13 (export pins hasattr-only; mut renamed def role_ratios in retro/retro_numbers.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_split_vibe_confine.py | keep | export pins plus recursive-grep rewrite and operand pins on real temp files; TemporaryDirectory with-block | 6 (export pins hasattr-only; mut aliased _under import in pipeline/vibe_confine.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_split_steps.py | keep | export pins plus gate veto, run_phase, webtest type and next_step on fixtures; tempfile in with-block | 9 (export pin hasattr-only; mut renamed def _after_dev in pipeline/steps.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_split_worktree.py | keep | export pins plus doc-path, requirement steps, nested wants and RefreshConflict attributes on real inputs | 8 (export pin hasattr-only; mut aliased refresh import in pipeline/worktree.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_split_worktree_merge.py | keep | export pins plus subject, sha, marker-state fixtures with addCleanup-stopped patches | 13 (export pin hasattr-only; mut aliased _GIT_VERSION import in pipeline/worktree_merge.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_stage_name_sync.py | keep | name regexes accept every phase dir the plan tools create; tracked_mkdtemp cleanup | 3 |
| agent-pipeline/tools/tests/test_stage_recall_packs.py | change | test_none named nothing; renamed to test_no_context_files_gives_empty_list, rest keep (tracked_mkdtemp) | 6 |
| agent-pipeline/tools/tests/test_stage_resolve.py | change | setUp left pipeline.json handle open; now with-block write; resolver pins keep | 5 |
| agent-pipeline/tools/tests/test_stage_sequence.py | keep | dry-run step order and flag effects on synthetic projects; PIPELINE_HOME subprocess env is explicit | 10 |
| agent-pipeline/tools/tests/test_stale_check_docs.py | keep | scans named pipeline docs for stale check wording plus decoy hits proving the scan works | 3 |
| agent-pipeline/tools/tests/test_stale_findings.py | keep | cited-line change marks maybe-fixed on a throwaway repo; tracked_mkdtemp cleanup | 4 |
| agent-pipeline/tools/tests/test_starter_tools.py | change | file handles left open by repo_with, draft and load; now with-blocks; detect and parser pins keep | 17 |
| agent-pipeline/tools/tests/test_step_state_parity.py | keep | cli_wave and step_state agree on each event fixture and on expected state | 1 |
| agent-pipeline/tools/tests/test_steps_names.py | keep | HEAD name pins plus final-phase step order and release steps on temp stage dirs (with-blocks, patch in with) | 7 (export pin hasattr-only; mut aliased BLOCKED import in pipeline/steps.py, pin FAILED, reverted) |
| agent-pipeline/tools/tests/test_steps_research_import.py | keep | research helper identity via steps re-export and steps_research import-free by AST walk; tracked_mkdtemp | 4 |
| agent-pipeline/tools/tests/test_strata_env.py | change | phase files written with open().write leaking handles; now with-blocks; probe and preflight pins keep | 8 |
| agent-pipeline/tools/tests/test_strip_qrun_prefix.py | keep | one leading prefix removed, anything else unchanged; pure function | 5 |
| agent-pipeline/tools/tests/test_subject_table.py | keep | commit and worktree subject validators pinned on one shared table | 2 |
| agent-pipeline/tools/tests/test_subprocess_env_home.py | keep | AST scanner for subprocess env= without HOME; fixtures pin offender and exempt forms; baseline may only shrink | 5 |
| agent-pipeline/tools/tests/test_suite_hygiene.py | keep | scanner pins import-time env writes, test-module imports, temp listing; fixtures and scratch-copy mutation check | 4 |
| agent-pipeline/tools/tests/test_swallow_audit.py | keep | audit best-effort paths log swallowed error with call name and keep return value; tracked_mkdtemp | 3 |
| agent-pipeline/tools/tests/test_swallow_scan.py | keep | swallow and broad rules on a fixture tree with decoys; defer marking and package counts; addCleanup | 7 |
| agent-pipeline/tools/tests/test_swallow_search_ask.py | keep | two swallowed errors in ask_code log one stderr line and keep return value; blocker file closed at once | 2 |
| agent-pipeline/tools/tests/test_swallow_localmodel_a.py | keep | each localmodel FIX logs one swallowed stderr line with call name and keeps fallback; quiet-path pins; tempfile cleanup via addCleanup | 13 |
| agent-pipeline/tools/tests/test_swallow_localmodel_b.py | keep | localdev, prereview FIX sites log swallowed line and keep fallback; tracked_mkdtemp cleanup | 4 |
| agent-pipeline/tools/tests/test_swallow_search_lsp.py | keep | lsp close and drain log the swallowed line and keep the cleanup effect | 2 |
| agent-pipeline/tools/tests/test_swallow_toplevel.py | keep | swallowed() writes one exact stderr line; top-level FIX sites log and keep return value; tmpdir via addCleanup | 5 |
| agent-pipeline/tools/tests/test_sync_caveman.py | keep | inlining, check mode and idempotence run the real tool in a scratch tree; addCleanup removes it | 3 |
| agent-pipeline/tools/tests/test_sync_compare.py | keep | real install compare: exit 0, not blocking, exit 10 on agent and practice drift; mkdtemp removed by addCleanup | 6 |
