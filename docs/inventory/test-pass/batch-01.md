# Per-file test pass: batch 01

| path | verdict | reason | tests-checked |
| --- | --- | --- | --- |
| agent-pipeline/tools/pipeline/phases_test.py | keep | production module listed in the batch, not a test file; phase flow read end to end, no test to mutate | 0 |
| agent-pipeline/tools/pipeline/tests/test_provider_literals.py | keep | names true; every load path asserts parsed values or a swallowed-error trap, TemporaryDirectory + addCleanup, cwd restored | 19 |
| agent-pipeline/tools/tests/integration/test_real_project.py | keep | opt-in via PIPELINE_PROJECT_DIR, read-only copy into temp dir; asserts real config values and step order | 3 |
| agent-pipeline/tools/tests/test_ab_caveman.py | keep | fake claude on PATH, budget math and call log asserted on real ab_caveman code; temp dir cleaned | 10 |
| agent-pipeline/tools/tests/test_acceptance.py | keep | runner/reviewer fakes, worktree cleanup asserted on failure paths, checklist rules asserted on plan_rules output | 22 |
| agent-pipeline/tools/tests/test_acceptance_log.py | keep | failed-log copy asserted on the reports dir after the checkout is dropped; worktrees back to one | 4 |
| agent-pipeline/tools/tests/test_acceptance_path_only.py | keep | path-only rule asserted with positive and negative command tables on acceptance_problems | 3 |
| agent-pipeline/tools/tests/test_acceptance_timing.py | keep | flag appended only to the hinted command, timings log content asserted, tracked_mkdtemp cleanup | 7 |
| agent-pipeline/tools/tests/test_affected_names.py | keep | name scan and CLI copy asserted on a fixture tree; decoy not listed; temp dir cleaned | 3 |
| agent-pipeline/tools/tests/test_affected_tests.py | keep | importer AST scan asserted on fixture tree; agent pin weak: mutation ran | 7; mutation: architect.md `affected.py` renamed, test_architect_and_reviewer_name_the_affected_cli FAILED, reverted |
| agent-pipeline/tools/tests/test_agent_cost.py | keep | totals, dedupe by message id, report sections and price math asserted on agent_cost output; temp dirs removed | 12 |
| agent-pipeline/tools/tests/test_agent_docs_rule.py | keep | pins agent-file rule text (weak): mutation ran; also asserts on TASK_TYPES code | 7; mutation: dev.md docs-prose clause dropped, test_dev_and_reviewer_never_edit_docs FAILED, reverted |
| agent-pipeline/tools/tests/test_agent_files.py | keep | scripted fake model drives the real tool loop; caps, error runs, path-escape and ledger asserted; rmtree cleanup | 22 |
| agent-pipeline/tools/tests/test_agent_frontmatter.py | keep | frontmatter model whitelist + commit-tool regex (pin, weak): mutation ran | 2; mutation: dev.md `model: haiku`->`bogus`, test_model_and_description FAILED, reverted |
| agent-pipeline/tools/tests/test_agent_model_tables.py | keep | frontmatter models matched to configuration tables; turn-cap pin weak: mutation ran | 4; mutation: sec-auditor.md `turns`->`steps`, test_sec_auditor_turn_caps_match_constants FAILED, reverted |
| agent-pipeline/tools/tests/test_agent_rules.py | keep | pins agent rule text (weak): mutation ran; cap/keyword checks assert on real files | 19; mutation: dev.md `mutation:` report line altered, test_dev_names_the_mutation_in_the_report FAILED, reverted |
| agent-pipeline/tools/tests/test_agent_scope_rule.py | keep | pins scope-rule text (weak): mutation ran | 3; mutation: dev.md BLOCKED/ESCALATE phrase dropped, test_dev_never_blocks_on_paths FAILED, reverted |
| agent-pipeline/tools/tests/test_agent_temp_rule.py | keep | pins scratchpad rule in agent files (weak): mutation ran; also asserts briefs.tail code output | 3; mutation: scout.md rule text shortened, test_named_agents_have_the_rule FAILED, reverted |
| agent-pipeline/tools/tests/test_ask_code_flow.py | keep | characterization over a synthetic repo with stub embedder/numpy/ctags; index, embed, retrieve, ask and main all asserted | 57 |
| agent-pipeline/tools/tests/test_ask_code_query.py | keep | query ranking and strata key lookup asserted on real ask_code/strata code; temp dir cleaned | 5 |
| agent-pipeline/tools/tests/test_ask_tail_escape.py | keep | ZWSP/RLO/BEL escaping asserted on cli_wave._ask_tail output; temp dir cleaned | 4 |
| agent-pipeline/tools/tests/test_askmodel.py | keep | llm request body, translate caps and quote-verified judge asserted with mocked transport; temp dir cleaned | 10 |
| agent-pipeline/tools/tests/test_atomic_writes.py | keep | fsync failure mid-write keeps earlier digest/log, injected at the write boundary; temp dirs cleaned | 2 |
| agent-pipeline/tools/tests/test_audit_context_haiku.py | keep | injected runner drives _related/main; down line, metrics row and prompt content asserted; temp repo cleaned | 8 |
| agent-pipeline/tools/tests/test_audit_context_is_test.py | keep | is_test asserted on positive and substring-decoy path tables; pure function, no I/O | 2 |
| agent-pipeline/tools/tests/test_audit_context_main.py | keep | main output lines, budget cut, MAX_FILES note and report grouping asserted on synthetic repo with lp patched | 16 |
| agent-pipeline/tools/tests/test_audit_context_sort.py | keep | order-independence and real lsp.show format both asserted on _sym_line; temp dir cleaned | 3 |
| agent-pipeline/tools/tests/test_audit_cost_caps.py | keep | --max-turns arg, setting default/override and remit verdict asserted on real code; temp dir cleaned | 5 |
| agent-pipeline/tools/tests/test_audit_enrich_write.py | keep | crash mid-write keeps original findings, success writes check; temp dir cleaned | 2 |
| agent-pipeline/tools/tests/test_audit_escalate.py | keep | ESCALATE routing, opus rerun step and turn caps asserted on real audit_phases/driver code | 7 |
| agent-pipeline/tools/tests/test_audit_freshness.py | keep | finish-stage-only freshness audit, batch composition and fix round asserted with stubbed steps | 8 |
| agent-pipeline/tools/tests/test_audit_parallel.py | keep | docs_overlap truth table, real-git beside/serial decision and batch ids asserted; temp repo cleaned | 7 |
| agent-pipeline/tools/tests/test_audit_remit.py | keep | remit filtering, severity split, roadmap split and verdict asserted on real clause/split code | 23 |
| agent-pipeline/tools/tests/test_audit_run.py | keep | every parser asserted on sample tool output; diff/key/exit codes and hung-tool crash on real runner | 14 |
| agent-pipeline/tools/tests/test_audit_run_main.py | keep | exact printed lines, exit codes, baseline diff and enrich tags asserted via patched parsers | 14 |
| agent-pipeline/tools/tests/test_audit_save_reply.py | keep | save-on-missing/empty and reaudit step ids asserted on real functions; temp dir cleaned | 5 |
| agent-pipeline/tools/tests/test_audit_sec_alerts.py | keep | pr-alerts step presence/order and brief content asserted with pr_active patched | 6 |
| agent-pipeline/tools/tests/test_audit_slice.py | keep | block-row inlining with decoy exclusion and 1 KB utf8-safe digest asserted on real functions | 12 |
| agent-pipeline/tools/tests/test_audit_suppressions.py | keep | added allow/noqa/type-ignore lines found in a real git diff with exact file:line; rmtree cleanup | 3 |
