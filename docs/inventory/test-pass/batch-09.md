# batch 09

| path | verdict | reason | tests-checked |
| --- | --- | --- | --- |
| agent-pipeline/tools/tests/test_plan_check_zero_tests.py | keep | asserts the zero-test error text on a synthetic stage; no weak test | 6 |
| agent-pipeline/tools/tests/test_plan_commands.py | keep | real git-repo scans with file:line asserts and fail-closed ScanError cases; no weak test | 29 |
| agent-pipeline/tools/tests/test_plan_context.py | keep | lp-stubbed goal/stage context with exact section asserts and metrics rows; no weak test | 17 |
| agent-pipeline/tools/tests/test_plan_context_cli.py | keep | CLI wiring asserts on rc and output text; no weak test | 3 |
| agent-pipeline/tools/tests/test_plan_context_haiku.py | keep | injected session runner asserts fallback model, prompt and metered usage; no weak test | 8 |
| agent-pipeline/tools/tests/test_plan_context_paths.py | keep | characterization of top_line/digest/recall/CLI with exact expected strings; no weak test | 29 |
| agent-pipeline/tools/tests/test_plan_context_phase.py | keep | notes-cap and cli wiring asserts on built plan-context text; no weak test | 12 |
| agent-pipeline/tools/tests/test_plan_context_tests.py | keep | with_tests pairing/ordering/cap/skip rules asserted on synthetic trees; no weak test | 11 |
| agent-pipeline/tools/tests/test_plan_cov_test.py | keep | coverage threshold behaviour asserted via synthetic runs; no weak test | 5 |
| agent-pipeline/tools/tests/test_plan_depends_check.py | keep | dependency lint errors/warnings asserted on synthetic entries; no weak test | 9 |
| agent-pipeline/tools/tests/test_plan_depends_line.py | keep | Depends: line parsing and errors asserted; no weak test | 7 |
| agent-pipeline/tools/tests/test_plan_docs_counts.py | keep | docs count rules asserted on synthetic stages; no weak test | 7 |
| agent-pipeline/tools/tests/test_plan_docs_target.py | keep | docs-target rule errors asserted; no weak test | 5 |
| agent-pipeline/tools/tests/test_plan_docs_wave.py | keep | docs wave placement asserted; no weak test | 5 |
| agent-pipeline/tools/tests/test_plan_dryrun.py | keep | dry-run builds nothing and calls no context; no weak test | 7 |
| agent-pipeline/tools/tests/test_plan_edit_affected.py | keep | Affected tests line defaulting/keeping asserted via real cli_plan runs; no weak test | 2 |
| agent-pipeline/tools/tests/test_plan_error_review.py | keep | error-review classification asserted; no weak test | 7 |
| agent-pipeline/tools/tests/test_plan_files_qrun.py | change | renamed test whose name claimed two functions but asserted one (name not true) | 5; mut set_task_field test-wrap to QRUN+value, red: test_set_task_field_does_not_double_wrap_a_wrapped_test |
| agent-pipeline/tools/tests/test_plan_fix_guard.py | keep | snapshot/diff/settle plus entry-point restore of lead Done: lines, all asserted; no weak test | 10 |
| agent-pipeline/tools/tests/test_plan_gap_cause.py | keep | gap-cause classification asserted; no weak test | 7 |
| agent-pipeline/tools/tests/test_plan_gaps.py | keep | Needs: literal checks asserted on synthetic stages incl. dependency exemption; no weak test | 12 |
| agent-pipeline/tools/tests/test_plan_gaps_open.py | keep | open_gaps reading and warning block asserted incl. non-utf8 and locked run; no weak test | 7 |
| agent-pipeline/tools/tests/test_plan_insert.py | keep | --before renumbering/cycle/started-task rules via real cli_plan runs; no weak test | 12 |
| agent-pipeline/tools/tests/test_plan_lint.py | keep | shared-file/test-env/ux-vars errors asserted on synthetic git repos; no weak test | 17 |
| agent-pipeline/tools/tests/test_plan_marker_select.py | keep | marker-empty rule asserted with fake collect argv plus real collect_count error paths; no weak test | 11 |
| agent-pipeline/tools/tests/test_plan_model_flag.py | change | open() without close replaced with a with-block so the file handle is closed (tempdir cleanup was already addCleanup) | 2; mut _architect_session opus tag to plan, red: test_opus_runs_one_opus_session |
| agent-pipeline/tools/tests/test_plan_neg_tag.py | keep | negative-tag rule asserted; no weak test | 3 |
| agent-pipeline/tools/tests/test_plan_open_edit.py | keep | open-edit rule asserted; no weak test | 4 |
| agent-pipeline/tools/tests/test_plan_openapi_pin.py | keep | pin-before-regen error matrix asserted across waves and deselect forms; no weak test | 8 |
| agent-pipeline/tools/tests/test_plan_ops_inputs.py | keep | Inputs: ops-row exemption rules incl. prefix non-match and production check_stage path; no weak test | 8 |
| agent-pipeline/tools/tests/test_plan_outputs.py | keep | output-path rules asserted against a synthetic git repo incl. git-ignored and absolute cases; no weak test | 14 |
| agent-pipeline/tools/tests/test_plan_parallel.py | keep | parallel-candidate warning and unchanged same-wave overlap rule asserted; no weak test | 7 |
| agent-pipeline/tools/tests/test_plan_parallel_files.py | keep | parallel-files rule asserted; no weak test | 3 |
| agent-pipeline/tools/tests/test_plan_phase_before.py | keep | phase-before ordering asserted; no weak test | 5 |
| agent-pipeline/tools/tests/test_plan_phase_overlap.py | keep | phase overlap rules asserted; no weak test | 8 |
| agent-pipeline/tools/tests/test_plan_pins.py | keep | pin rules asserted on synthetic stages; no weak test | 10 |
| agent-pipeline/tools/tests/test_plan_prereq.py | keep | prereq: warning text rules plus edit-task --depends wave moves via real cli_plan; no weak test | 16 |
| agent-pipeline/tools/tests/test_plan_problem.py | keep | Problem kind/level table plus AST scan that every emitted kind is registered; no weak test | 16 |
| agent-pipeline/tools/tests/test_plan_ptest_selector.py | keep | ptest selector match rules asserted incl. glob, planned and dependency cases; no weak test | 29 |
