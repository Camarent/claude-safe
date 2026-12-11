# batch 06

| path | verdict | reason | tests-checked |
|---|---|---|---|
| agent-pipeline/tools/tests/test_hook_messages_lp.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_host_agents_render.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_image_files.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_image_pins.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_import_cycles.py | keep | test_no_cycles scans the real import graph; decoy test proves the finder sees a cycle | test_no_cycles; test_cycle_finder_sees_a_cycle |
| agent-pipeline/tools/tests/test_incidents.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_index_step.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_install_check.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_install_claude_config.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_jq_note.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_json_extract.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_json_prompts.py | change | two test names did not state the claim; renamed to *_ends_with_json_answer_tail | test_gate_prompt_ends_with_json_answer_tail (mutation: Be strict. -> Be lax. in escalation_gate.build_prompt, red, reverted); test_review_rules_end_with_json_answer_tail; test_translate_prompt (mutation: symbols -> symbolz in askmodel.translate prompt, red, reverted) |
| agent-pipeline/tools/tests/test_jsonl_readers.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_keep_reason_gate.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_launch_note_docs.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_lead_context.py | keep | tests assert real output; test_silent asserts empty stderr text | test_silent (mutation: if line: -> if True: in lead_context.check, red, reverted); others read as strong |
| agent-pipeline/tools/tests/test_lead_context_dir.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_lead_cost.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_lead_cost_whole.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_lead_returns.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_leads_empty_and_goal.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_leads_for_runs.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_leads_related.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_leads_slices.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_ledger.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_limit_probe.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_limit_wait.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_limits.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_limits_env.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_limits_measure.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_link_private.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_linkguard.py | keep | git mocks only simulate failure; each test asserts the guard result | AST scan: 1-2 asserts per test, mocks only on git failure paths |
| agent-pipeline/tools/tests/test_lint_config.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_literals_settings.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_load_map.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_local_merge.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_local_nav_route.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_local_paths.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
| agent-pipeline/tools/tests/test_localdev.py | keep | tests assert the behaviour in their name; no weak test found | assert-count scan of every test; none without an assertion |
