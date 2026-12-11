# batch 04 per-file pass

| path | verdict | reason | tests-checked |
| --- | --- | --- | --- |
| agent-pipeline/tools/tests/test_docs_step_links.py | keep | asserts pin the links-cmd brief text and the pr-ready gate list | 4 |
| agent-pipeline/tools/tests/test_docs_step_modules.py | keep | asserts pin the lp nav note and the no-module-list rule in the brief | 5 |
| agent-pipeline/tools/tests/test_done_when_manual.py | keep | asserts pin MANUAL: acceptance and the sentence-error rule | 7 |
| agent-pipeline/tools/tests/test_driver_edges.py | keep | asserts pin refusal, truncation, ask_main and held-back task dispatch | 10 |
| agent-pipeline/tools/tests/test_driver_mutation_timeout.py | keep | asserts pin gate-kind env and the mutation timeout window | 5 |
| agent-pipeline/tools/tests/test_driver_no_path_block.py | keep | asserts pin that an outside-path DONE is reported, not BLOCKED | 1 |
| agent-pipeline/tools/tests/test_driver_robustness.py | keep | asserts pin signal kills, stop flag, cache and error results | 12 |
| agent-pipeline/tools/tests/test_driver_script.py | keep | asserts pin timeout kills, env override and arg-space quoting | 11 |
| agent-pipeline/tools/tests/test_driver_script_timeout_blocked.py | keep | asserts pin BLOCKED verdict and the single acceptance row | 2 |
| agent-pipeline/tools/tests/test_driver_wait_signals.py | keep | asserts pin real exit codes 143/130 on SIGTERM/SIGINT | 2 |
| agent-pipeline/tools/tests/test_e1.py | keep | asserts pin every E1(a)-(d) event and model choice on event logs | 26 |
| agent-pipeline/tools/tests/test_empty_report_recovery.py | keep | asserts pin reviewer dispatch only on commit + green evidence | 5 |
| agent-pipeline/tools/tests/test_empty_tests.py | keep | asserts pin the no-assert detector incl. markers and helpers | 16 |
| agent-pipeline/tools/tests/test_entry.py | keep | asserts pin banner/done/limit lines, flags and exit codes | 10 |
| agent-pipeline/tools/tests/test_entry_aliases.py | keep | asserts pin run/feature alias routing via mock call args | 9 |
| agent-pipeline/tools/tests/test_entry_shims.py | keep | asserts pin clean exit (code 0, no Traceback) on --help for each shim | 1 |
| agent-pipeline/tools/tests/test_env_repair.py | keep | asserts pin env-red dispatches repair script, not a dev round | 9 |
| agent-pipeline/tools/tests/test_escalation_docs.py | keep | asserts pin E1-E4 wording word-for-word in every agent doc | 10 |
| agent-pipeline/tools/tests/test_escalation_gate.py | keep | asserts pin veto only on real quotes and fail-open judge paths | 10 |
| agent-pipeline/tools/tests/test_escalation_gate_gaps.py | keep | asserts pin fail-open on judge failure and unwritable log | 6 |
| agent-pipeline/tools/tests/test_escalation_gate_input.py | keep | asserts pin prompt sections, budget cuts and missing_fact veto | 11 |
| agent-pipeline/tools/tests/test_escalation_ladder.py | keep | asserts pin sonnet moves and lead blocks on the ladder | 6 |
| agent-pipeline/tools/tests/test_escalation_no_routing.py | keep | asserts pin that no path/topic/count routing survives in guarded files | 5 |
| agent-pipeline/tools/tests/test_est_tokens.py | keep | asserts pin the exact estimate formula; mutation on the divisor failed 2 tests | 3 |
| agent-pipeline/tools/tests/test_explore.py | keep | asserts pin missing-repo None and live-tree explore behaviour | 2 |
| agent-pipeline/tools/tests/test_explore_context_partial.py | keep | asserts pin PARTIAL label and seed-lead collection | 8 |
| agent-pipeline/tools/tests/test_extra_review_round.py | keep | asserts pin extra-round dispatch with verbatim findings, then lead | 5 |
| agent-pipeline/tools/tests/test_extra_tools_cli.py | keep | asserts pin rows/version/install/check; mutation on the root guard failed the noop test | 23 |
| agent-pipeline/tools/tests/test_extra_tools_has.py | keep | asserts pin exact apt line match vs substring elsewhere | 3 |
| agent-pipeline/tools/tests/test_failing_ids.py | keep | asserts pin parsed failing ids and the 10-id cap | 2 |
| agent-pipeline/tools/tests/test_feature.py | keep | asserts pin follow polling, pass counts and merge exclusion | 5 |
| agent-pipeline/tools/tests/test_feature_retro.py | keep | asserts pin retro sections, gate stats and out-file VERDICT line | 13 |
| agent-pipeline/tools/tests/test_feature_retro_lsp_health.py | keep | asserts pin the exact lsp-health line presence rule | 3 |
| agent-pipeline/tools/tests/test_final_check.py | keep | asserts pin gate command set, fix round and lead escalation | 12 |
| agent-pipeline/tools/tests/test_final_check_tail.py | keep | asserts pin FAIL lines shown, warnings not masking them | 1 |
| agent-pipeline/tools/tests/test_final_test_rerun.py | keep | asserts pin rerun-before-fix on moved head and pass-skips-fix | 6 |
| agent-pipeline/tools/tests/test_finaltest_flaky.py | keep | asserts pin flaky vs pre-existing red verdicts and worktree cleanup | 20 |
| agent-pipeline/tools/tests/test_findroot.py | keep | asserts pin git/worktree/root-flag precedence in find_root | 6 |
| agent-pipeline/tools/tests/test_finish_phase.py | keep | asserts pin finish-phase detection, ensure_finish and retro wiring | 6 |
