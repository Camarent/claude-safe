# Per-file pass: batch 05

Verdicts per test file. Method: each test read; behaviour name checked against assert; weak tests (text pin, mock-only, assert-only) get one mutation named in tests-checked.

| path | verdict | reason | tests-checked |
|---|---|---|---|
| agent-pipeline/tools/tests/test_fix_plan_cite_rule.py | keep | brief text pin is the rule itself; name true | 1 test read; mutation (cite-by-symbol clause removed from fix_step brief in audit_phases) fails the test |
| agent-pipeline/tools/tests/test_fix_plan_newest_report.py | keep | real report selection via phases._test_phases; names true | 2 tests read |
| agent-pipeline/tools/tests/test_fix_stale.py | keep | brief retry and feature-name rules pinned on fix_step output | 2 tests read |
| agent-pipeline/tools/tests/test_flag_resolved.py | keep | behaviour (each RESOLVED logged once) asserted on the event log | 1 test read |
| agent-pipeline/tools/tests/test_gate_ci_path.py | keep | CI PATH and env behaviour asserted on real gate kw and env | 13 tests read |
| agent-pipeline/tools/tests/test_gate_cov_exit.py | keep | cov exit code and gate env asserted on real runner | 5 tests read |
| agent-pipeline/tools/tests/test_gate_hygiene.py | keep | secret finding, clean file, temp removal asserted on scan_diff | 6 tests read; mutation (scan_diff returns [] after running the scan) fails the fake-key finding test |
| agent-pipeline/tools/tests/test_gate_record.py | keep | tree hash, record log and find_passed asserted | 9 tests read |
| agent-pipeline/tools/tests/test_gate_record_timing.py | keep | warn limits and check over real records asserted; rc unchanged asserted | 13 tests read |
| agent-pipeline/tools/tests/test_gate_secrets_binary.py | keep | requires_binary skip reason and missing gitleaks note asserted | 3 tests read |
| agent-pipeline/tools/tests/test_gate_tail.py | keep | tail with FAIL-first and warning drop asserted on gate_tail output | 6 tests read |
| agent-pipeline/tools/tests/test_git_names.py | keep | spaces and non-ASCII names asserted on three real git readers | 3 tests read |
| agent-pipeline/tools/tests/test_git_paths.py | keep | octal unquote and imported_by_changes asserted on real git repo | 4 tests read |
| agent-pipeline/tools/tests/test_gitx.py | keep | out, try_out, run, ignored and timeout asserted on real git | 7 tests read |
| agent-pipeline/tools/tests/test_gitx_added_lines.py | keep | added line numbers and keys asserted on a diff fixture | 1 test read |
| agent-pipeline/tools/tests/test_gate_time_config.py | keep | config defaults and overrides asserted via project(); literal scan is the no-literal rule | 8 tests read |
| agent-pipeline/tools/tests/test_gates.py | keep | gate run, CI drift and wiring asserted on real results; run_all len catches stop-at-first-red | 11 tests read |
| agent-pipeline/tools/tests/test_gates_final.py | change | removed hasattr assert that pinned nothing about the preflight and the unused branches import; preflight test now asserts the commands it asks for | 11 tests read, 11 pass; comment on the merge-commands line reworded; mutation (gates_final on merge) fails the changed preflight test |
| agent-pipeline/tools/tests/test_gates_merge.py | keep | merge gate selection, red fix step and metrics kinds asserted on real runs | 11 tests read |
| agent-pipeline/tools/tests/test_gate_slots.py | keep | one slot never overlaps, cap peak and free-on-exit asserted with real threads | 9 tests read |
| agent-pipeline/tools/tests/test_gates_parallel.py | keep | concurrency, waves and parallel config validation asserted on real runs | 13 tests read |
| agent-pipeline/tools/tests/test_gatewatch.py | keep | change list, cut snapshot, offenders and environment asserted on real folders | 16 tests read |
| agent-pipeline/tools/tests/test_generated.py | keep | generated-marker head rule and plan warning asserted on real repo | 9 tests read |
| agent-pipeline/tools/tests/test_graph_decide_branches.py | keep | unmerged branch ask and final-phase counts asserted on decide output | 8 tests read |
| agent-pipeline/tools/tests/test_graph_hold_unmerged.py | keep | dependent held until dep merged asserted on held set and dispatches | 7 tests read |
| agent-pipeline/tools/tests/test_graph_merge_modify_delete.py | keep | superset rule asserted on real job files; prompt test is a text pin of the rule name | 4 tests read; mutation (modify/delete clause removed from SUPERSET_RULE in graph_merge_fix) fails the prompt test |
| agent-pipeline/tools/tests/test_graph_merge_skip.py | keep | skipped and already-merged waves asserted on dispatched step | 5 tests read |
| agent-pipeline/tools/tests/test_graph_reopen_after_cleanup.py | keep | settled task not reopened asserted; line with the disjunction is loose, the reopened and dispatched asserts carry the rule | 5 tests read |
| agent-pipeline/tools/tests/test_guard_fail_closed.py | keep | unexpected exception denies with exit 2 asserted on guard output | 4 tests read |
| agent-pipeline/tools/tests/test_guard_files_preflight.py | keep | hook command text pin of stderr redirect and exit codes is the guard contract | 2 tests read; mutation (`>&2` changed to `>&1` in the cs-cmd-guard hook of settings.json) fails the stderr test |
| agent-pipeline/tools/tests/test_guidelines.py | keep | language detection by marker and no deep walk asserted on temp repos | 4 tests read |
| agent-pipeline/tools/tests/test_guidelines_brief.py | keep | served guideline files and brief names asserted | 6 tests read |
| agent-pipeline/tools/tests/test_guidelines_digest.py | keep | digest sections, cap and cut marker asserted on output | 5 tests read |
| agent-pipeline/tools/tests/test_heredoc_pins.py | keep | heredoc stripping and bash kind asserted on inputs | 3 tests read |
| agent-pipeline/tools/tests/test_honest_numbers_docs.py | keep | doc contract words pinned on shipped docs; the docs step keeps them | 3 tests read |
| agent-pipeline/tools/tests/test_hook_commands.py | keep | hook names, fail-open exit and bare-binary check asserted on real hook commands | 7 tests read |
| agent-pipeline/tools/tests/test_hook_messages_cmd.py | keep | first-line forms and silent rewrite asserted on hook output | 7 tests read |
| agent-pipeline/tools/tests/test_hook_messages_guards.py | keep | first line of each guard reason asserted; text is the contract the agent reads | 4 tests read |
| agent-pipeline/tools/tests/test_graph_merge_units.py | change | file read in full (674 lines): five duplicate graph_merge_fix job_info patches in setUp and test bodies removed; test_script_done_skips_the_fix_and_refreshes_index_once renamed to dispatches_the_next_wave (index refresh was not asserted); prompt pins are the dispatch contract | 48 tests green on rerun; read in full. test_script_done_skips_the_fix_and_dispatches_the_next_wave: now logs report `VERDICT: DONE` and asserts the exact dispatch list; mutation `!= FAIL` -> `!= DONE` in `_script_merge` leaves it green through `decide` (a DONE report is satisfied in `_merge_wave` before the verdict check), so test_script_merge_done_returns_none_without_fix calls `_script_merge` directly on the DONE log: that mutation turns it red, 17 FAIL-path tests go red |
