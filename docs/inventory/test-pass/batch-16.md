# Per-file test pass: batch 16

| path | verdict | reason | tests-checked |
| --- | --- | --- | --- |
| agent-pipeline/tools/tests/test_sync_prune.py | keep | dry run and apply move stale files to backup, never delete; user files untouched | 6 names and asserts |
| agent-pipeline/tools/tests/test_sync_pycache.py | keep | apply removes pycache under tools, dry run keeps it | 2 names and asserts |
| agent-pipeline/tools/tests/test_sync_script.py | keep | sync refuses off master and under driver lock, compare exit codes asserted | 10 names and asserts |
| agent-pipeline/tools/tests/test_task_gates.py | keep | gate clearing rules; many collaborators mocked (fragile), outcomes asserted | 39 names and asserts; mutation: no-worktree verdict BLOCKED to FAIL, test_no_job_worktree_is_blocked red |
| agent-pipeline/tools/tests/test_task_line_format.py | keep | writer and reader agree on plain and boxed task bullets | 8 names and asserts |
| agent-pipeline/tools/tests/test_task_text.py | keep | Task field parser ignores mid-line text and fenced blocks, fence rules asserted | 19 names and asserts |
| agent-pipeline/tools/tests/test_taskgates_docs_only.py | keep | docs-only change skips gate with reason; any code file or unknown git state runs gates | 7 names and asserts |
| agent-pipeline/tools/tests/test_tasks_file_depends.py | keep | Depends read from task file, must precede wave, no duplicates, missing file ignored | 4 names and asserts |
| agent-pipeline/tools/tests/test_testrun.py | keep | run verdicts: done, blocked on unreadable brief or timeout, linked write fails | 31 names and asserts |
| agent-pipeline/tools/tests/test_testrun_maindirt.py | keep | main-checkout dirt blocks, link write fails, clean run unchanged; collaborators mocked | 9 names and asserts; mutation: outside_verdict BLOCKED to FAIL, test_main_dirt_is_blocked red |
| agent-pipeline/tools/tests/test_testrun_no_doc_gates.py | keep | no doc gate name in testrun; job changing a cited file is not failed | 2 names and asserts |
| agent-pipeline/tools/tests/test_testrun_uall.py | keep | new untracked dir is scanned for imports; mutation: -uall removed from status call, test red | 1 name and assert, 1 mutation |
| agent-pipeline/tools/tests/test_text_arg.py | keep | @file and literal text read the same in both search modules; missing file raises | 1 name, 4 asserts |
| agent-pipeline/tools/tests/test_tmp_leak.py | keep | leak detector: leaking test detected, clean tests leave no temp dir | 5 names and asserts |
| agent-pipeline/tools/tests/test_tool_literals.py | keep | timeouts and remote name come from configuration, not literals | 4 names and asserts |
| agent-pipeline/tools/tests/test_tool_probe.py | keep | peer range and knip entry checks give ok or a reason | 10 names and asserts |
| agent-pipeline/tools/tests/test_tool_probe_needed.py | keep | a task test line naming a tool makes its failure fail; unnamed tool only warns | 4 names and asserts |
| agent-pipeline/tools/tests/test_tool_probe_plan.py | keep | plan check flags tool blocks only when the tool is used and not ok | 11 names and asserts |
| agent-pipeline/tools/tests/test_triggers_signals.py | keep | trigger signals: quiet, high effort, review rounds, escalations, stuck asks | 12 names and asserts |
| agent-pipeline/tools/tests/test_tuning_config.py | keep | env error pattern, gate skip paths and file names from tuning config | 3 names and asserts |
| agent-pipeline/tools/tests/test_typing_g2.py | keep | every public def of the plan_check group has a return type; mutation: check_stage return annotation removed, test red; count pin kept | 2 names, 1 mutation |
| agent-pipeline/tools/tests/test_typing_groups.py | keep | return annotation rule and its checker flags a missing annotation | 2 names and asserts |
| agent-pipeline/tools/tests/test_ui_inventory_check.py | keep | UI inventory: unreachable screen, dead link, glossary terms, bad input exit codes | 14 names and asserts |
| agent-pipeline/tools/tests/test_ui_process_docs.py | keep | UI process rule sections carry their rule words; removed rule fails | 5 names and asserts; mutation: sign-off removed from architect.md rule line, test_rule_sections_carry_the_rule_words red |
| agent-pipeline/tools/tests/test_util_jsonl.py | keep | jsonl reader skips torn and blank lines, missing file is empty | 5 names and asserts |
| agent-pipeline/tools/tests/test_util_state_writes.py | keep | atomic state write keeps old file on failure, append repairs torn line | 5 names and asserts |
| agent-pipeline/tools/tests/test_util_swallowed.py | keep | swallowed error writes one stderr line with place and type | 1 name and assert |
| agent-pipeline/tools/tests/test_ux_run.py | change | no-block test now also asserts the VERDICT: FAIL output, not only exit code; mutation: verdict prefix removed, test red | 12 names, 1 mutation |
| agent-pipeline/tools/tests/test_ux_shots_args.py | keep | screenshot extension flag added only when configured or dir given | 7 names and asserts |
| agent-pipeline/tools/tests/test_verdict_escalate_zero.py | keep | zero-count pass versus escalate rules, quoted counts ignored | 12 names and asserts |
| agent-pipeline/tools/tests/test_verdict_roles.py | keep | final verdict word accepted per role, partial pass and bad bullets blocked | 24 names and asserts |
| agent-pipeline/tools/tests/test_verdicts_stub.py | keep | stub fail is unclear, reviewer-only rule, missing note names finding list | 6 names and asserts |
| agent-pipeline/tools/tests/test_vibe_bakeoff.py | keep | candidate and setup-versus-model classification of failed runs | 22 names and asserts |
| agent-pipeline/tools/tests/test_vibe_blocked_report.py | keep | blocked fallback run writes an escalate report; clean failure unchanged | 4 names and asserts |
| agent-pipeline/tools/tests/test_vibe_guard.py | keep | large guard suite (1005 lines); names and asserts reviewed | 109 names and asserts; mutation: push subcommand match broken, test_git_push_denied red |
| agent-pipeline/tools/tests/test_vibe_prompt.py | keep | prompt rules, lp lines before grep, read dirs and frontmatter parsing | 19 names and asserts |
| agent-pipeline/tools/tests/test_warm_index.py | keep | indexer started once per minute, failure never raises | 4 names and asserts |
| agent-pipeline/tools/tests/test_wave.py | keep | wave run: dead lock takeover, status, scratch dir left by dry run | 29 names and asserts |
| agent-pipeline/tools/tests/test_wave_blocked_copy.py | keep | blocked phase writes feature copy, clean start removes it, banners unchanged; collaborators mocked | 6 names and asserts; mutation: feature copy written to BLOCKED.md.bak, test_blocked_phase_writes_feature_copy red |
