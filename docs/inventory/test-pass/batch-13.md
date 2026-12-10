# Per-file test pass, batch 13

Method: per file, read every test name and its assert, setup and cleanup lines (grep of def, assert, addCleanup, TemporaryDirectory, mkdtemp, patch lines; full bodies where the verdict depends on them). Judge per test: (a) fails when the behaviour in its name breaks, (b) name is true, (c) setup minimal, (d) cleanup guaranteed (addCleanup, TemporaryDirectory, patch.dict started in setUp, tracked_mkdtemp). Weak tests get one mutation on the production line they name; the result is in tests-checked. No row rests on a scan alone.

| path | verdict | reason | tests-checked |
| --- | --- | --- | --- |
| agent-pipeline/tools/tests/test_research_steps.py | keep | every test asserts the dispatch action, role, model and prompt text of research steps; temp dir by tracked_mkdtemp, patch.dict by addCleanup | 10 tests, read |
| agent-pipeline/tools/tests/test_retro_consistency.py | keep | digest and lead-row checks assert the returned findings; test_both_names_counted asserts a regex on the LP_RE constant, weak but names a real rule (both local.py and lp spellings) | 5 tests, read; test_both_names_counted: mutation `return kind` in the `if kind:` branch of lp_share._bash_kind replaced by `return "grep"`, RED (AssertionError: False is not true : lp find x), restored |
| agent-pipeline/tools/tests/test_retro_denials.py | keep | row and count asserts on the logged objects; temp log by addCleanup | 5 tests, read |
| agent-pipeline/tools/tests/test_retro_followups.py | keep | report-why, stale-section and cache asserts on real values; temp dirs tracked | 14 tests, read; test_reason_on_verdict_line_wins: mutation `if m.group(1).strip():` forced to `if False:` in cli_orch_verdicts._report_why, RED (got 'FAIL' not 'pytest x failed'), restored |
| agent-pipeline/tools/tests/test_retro_lessons_check.py | keep | exit code and message asserts on the lessons checker; real-doc test checks doc shape only (documented in test); temp dir tracked | 6 tests, read |
| agent-pipeline/tools/tests/test_retro_nav_share.py | keep | role line, share and calls asserts; golden output pinned; temp dirs tracked | 13 tests, read |
| agent-pipeline/tools/tests/test_retro_numbers.py | keep | numeric and text asserts on the metric signals; temp dirs tracked; one tempfile closed by addCleanup | 32 tests, read |
| agent-pipeline/tools/tests/test_retro_numbers_golden.py | keep | golden output asserts the full printed report; temp dir tracked | 2 tests, read |
| agent-pipeline/tools/tests/test_retro_numbers_lead.py | keep | lead cost line asserts; temp dirs by addCleanup | 5 tests, read |
| agent-pipeline/tools/tests/test_retro_numbers_more.py | keep | context, budget, wave and prereview asserts on values; temp dirs by addCleanup or with-block | 19 tests, read |
| agent-pipeline/tools/tests/test_retry_addendum.py | keep | addendum text and event asserts; mkdtemp removed by addCleanup | 10 tests, read |
| agent-pipeline/tools/tests/test_retry_blocked_check.py | keep | blocked-check event and retry asserts; temp dir by addCleanup | 7 tests, read |
| agent-pipeline/tools/tests/test_retry_conflict.py | keep | conflict record, reason and clean-job asserts; worktree removed by addCleanup | 2 tests, read |
| agent-pipeline/tools/tests/test_retry_conflict_no_dev.py | keep | blocked report and no-dispatch asserts; worktree removed by addCleanup | 2 tests, read |
| agent-pipeline/tools/tests/test_retry_merge_chain.py | keep | superset and merge-fix chain asserts; temp dirs by addCleanup | 11 tests, read |
| agent-pipeline/tools/tests/test_retry_note_help.py | change | source-pin test matched the module docstring, not the help text; now checks the help= line that carries the phrase | test_note_help_names_replacement_text (mutation: help text phrase changed in cli_orch.py, RED, restored); test_runbook_names_replacement_text (kept) |
| agent-pipeline/tools/tests/test_retry_note_lint.py | keep | lint message asserts and refusal cases; CLI tests use with-blocks for temp dirs | 15 tests, read |
| agent-pipeline/tools/tests/test_retry_pick.py | keep | picked-commit order, history and refusal asserts on real repo; tracked temp dir | 5 tests, read |
| agent-pipeline/tools/tests/test_retry_pick_conflict.py | keep | conflict reason lines and no-rebase-state asserts; temp dir by addCleanup | 9 tests, read |
| agent-pipeline/tools/tests/test_retry_pick_history.py | keep | history cut and refresh-kept asserts; short, no temp files | 3 tests, read |
| agent-pipeline/tools/tests/test_retry_prereq_warning.py | keep | warning text and recorded-event asserts; temp dirs by addCleanup | 13 tests, read |
| agent-pipeline/tools/tests/test_retry_rebase_block.py | keep | block message and clean-job asserts; temp dir by addCleanup | 3 tests, read |
| agent-pipeline/tools/tests/test_retry_refresh.py | keep | rebase, abort and discard asserts; temp dir by addCleanup | 7 tests, read |
| agent-pipeline/tools/tests/test_retry_sonnet.py | keep | escalation model asserts for each E1 case and the decoys; no temp files | 9 tests, read |
| agent-pipeline/tools/tests/test_retry_verify.py | keep | verify and mutation-red asserts; mocks stopped by addCleanup | 4 tests, read |
| agent-pipeline/tools/tests/test_review_ccn.py | keep | dispatch model and why asserts carry the rule (reviewer stays haiku, no ccn step); hasattr pin is a weak second check, the dispatch assert is the one that fails on a break | 2 tests, read |
| agent-pipeline/tools/tests/test_review_guard.py | keep | allow and deny asserts on bash and edit paths; env patch.dict and temp dirs by addCleanup | 44 tests, read |
| agent-pipeline/tools/tests/test_review_guard_report.py | keep | report path and denial asserts; temp dir by addCleanup | 5 tests, read |
| agent-pipeline/tools/tests/test_review_reset.py | keep | reset, marker and recovery asserts on the job tree; temp dir by addCleanup | 12 tests, read |
| agent-pipeline/tools/tests/test_reviewer_env.py | keep | gate variable reaches reviewer, absent without setting; temp dirs and patch.dict by addCleanup | 3 tests, read |
| agent-pipeline/tools/tests/test_reviewer_mutation_rule.py | keep | rule-sentence location and the copy-without-rule pin; scratch is a string, no file | 2 tests, read |
| agent-pipeline/tools/tests/test_reviewer_verdict_word.py | keep | verdict words in rule and retry hint, negation and outside-rule cases; scratch is a string, no file | 5 tests, read |
| agent-pipeline/tools/tests/test_rework_ladder.py | keep | rework ladder model asserts and E1(c) reason; no temp files | 5 tests, read |
| agent-pipeline/tools/tests/test_routed_counter.py | keep | provider-failure and event asserts; mocks by addCleanup, temp dir by addCleanup | 7 tests, read |
| agent-pipeline/tools/tests/test_routing_log.py | keep | off_rule and unlogged_routes asserts; E1(b) threshold mutated to 0, RED (two tests), restored; AST import pin kept as the design rule | 14 tests, read; test_e1b_with_one_escalate_is_off_rule: mutation `< E4_ESCALATES` to `< 0` in routing_log.off_rule, RED, restored |
| agent-pipeline/tools/tests/test_routing_log_cost.py | keep | missing-session and total-line asserts; temp dir tracked | 5 tests, read |
| agent-pipeline/tools/tests/test_routing_log_dispatch.py | keep | why and model asserts on routed dispatches; temp file removed by addCleanup | 10 tests, read |
| agent-pipeline/tools/tests/test_routing_log_opus.py | keep | opus route and refusal asserts; temp dir tracked, patch.dict by addCleanup | 6 tests, read |
| agent-pipeline/tools/tests/test_run.py | keep | Run.from_args fields, frozen and at() copy asserts; setup minimal | 3 tests, read |
