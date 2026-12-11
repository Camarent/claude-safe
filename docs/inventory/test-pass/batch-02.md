# Per-file test pass, batch 02

Verdict per file: keep, change, merge or delete. Mutation runs: one per weak test, named in tests-checked.

| path | verdict | reason | tests-checked |
| --- | --- | --- | --- |
| agent-pipeline/tools/tests/test_audit_ui_e2e.py | keep | ui e2e finding and audit rounds assert outcomes | 16 tests read; assert on ui_e2e_finding result |
| agent-pipeline/tools/tests/test_block_causes.py | keep | block causes count by keyword rules, cite wins over gate | 5 tests read; cite-over-gate test names its mutation |
| agent-pipeline/tools/tests/test_blocked_dev_verify.py | keep | blocked dev verify step routes to dispatch, ask or red | 11 tests read; assert on returned action and role |
| agent-pipeline/tools/tests/test_blocked_feature_copy.py | keep | BLOCKED file written to phase and feature copies | 5 tests read; assert on file contents and existence |
| agent-pipeline/tools/tests/test_blocked_retry_hint.py | keep | retry hint names the note verdicts per step kind | 5 tests read; mutation: suggested note dropped on the step branch of _ask_text in pipeline/cli_wave_ask.py, test_dev_step, test_review_step and test_reviewer_step red, reverted; the command-line branch has no test (mutation there stayed green) |
| agent-pipeline/tools/tests/test_branch_leak.py | keep | driver scenario leaves the real checkout branch unchanged | 1 test read; branch state compared before and after |
| agent-pipeline/tools/tests/test_brief_shell_rules.py | keep | every role brief states the Bash rules | 2 tests read; mutation: "One Bash command per call" changed to "per turn" in pipeline/briefs.py, dev, reviewer and architect subtests red, reverted |
| agent-pipeline/tools/tests/test_brief_task_path.py | keep | dev and reviewer prompts carry the absolute task path | 2 tests read; assert on path in prompt |
| agent-pipeline/tools/tests/test_brief_worktree_cwd.py | keep | dev prompt names worktree root as current directory | 2 tests read; second test is a NotIn wording pin with a positive rule check |
| agent-pipeline/tools/tests/test_brieflint.py | keep | brief lint rule per case, one rule per test | 31 tests read by name; terse names (test_tail, test_no_allow) left as is |
| agent-pipeline/tools/tests/test_briefs_agent_files.py | keep | agent files state the rules the briefs rely on | 6 tests read; mutations in agents/arch-auditor.md (rerun sentence), agents/architect.md (baseline sentence), agents/architect/rare-rules.md (coverage sentence), agents/dev.md (CCN sentence): each named test red (test_auditors_and_docs_writer_state_rerun_and_symbol_rules, test_dev_and_architect_state_baseline_rules, test_architect_states_coverage_test_rule, test_dev_file_states_tooling_block_and_ccn_rules), reverted; test_checker_reports_file_without_git_c_rule is a self-check of the phrase helper |
| agent-pipeline/tools/tests/test_briefs_dbstart.py | keep | db start line reaches the dev brief only when present | 6 tests read; assert on brief text with and without line |
| agent-pipeline/tools/tests/test_briefs_docs_rule.py | keep | docs belong to the docs step in every brief | 7 tests read; mutation: "never edit a doc" changed to "may edit a doc" in pipeline/briefs_notes.py, test_dev, test_fix, test_reviewer and test_mixed_task red, reverted |
| agent-pipeline/tools/tests/test_briefs_header.py | keep | test-file pattern header reaches the dev prompt | 7 tests read; assert on prompt and note content and unread-path cases |
| agent-pipeline/tools/tests/test_briefs_headless_grep.py | keep | dev brief refuses recursive grep in headless runs | 1 test; mutation: HEADLESS_GREP_NOTE wording in pipeline/configuration/planning.py, test_dev_brief_says_recursive_grep_is_refused red, reverted |
| agent-pipeline/tools/tests/test_briefs_mutation_rule.py | keep | mutation line only for mutation or test-file tasks | 3 tests read; mutation: "Name the mutation in the report" changed to "Name the change" in pipeline/briefs_notes.py, test_done_asking and test_predicted_test_file red, negative test green, reverted |
| agent-pipeline/tools/tests/test_briefs_rules.py | keep | brief rule phrases per role | 22 tests read; mutations in pipeline/briefs_notes.py: tooling line (test_dev_brief_says_tooling_block_names_cause red), cite line (test_dev_brief_forbids_citing_line_numbers red), lizard note (3 lizard tests red), ci-drift note (test_ci_drift red), public-words note (test_public_words red); all reverted. The 4 note tests compared the constant with itself and stayed green under mutation: changed to literal wording in this pass. test_dev_brief_states_every_bash_rule shares the briefs.py line of the shell-rules mutation, not run separately. CCN, cs-devtools, INDEX, affected, reviewer-intent and docs-edit pins not mutated |
| agent-pipeline/tools/tests/test_briefs_tuning.py | keep | brief size caps and findings inlining | 19 tests read; assert on slice length and content |
| agent-pipeline/tools/tests/test_ccn_search_units.py | keep | grep and find call classification for the share count | 4 tests read; assert on classify and share results |
| agent-pipeline/tools/tests/test_check_bakeoff_result.py | keep | bakeoff report checks, one problem per rule | 10 tests read; assert on problem lists |
| agent-pipeline/tools/tests/test_ci_clean.py | keep | ci clean removes only new untracked files | 7 tests read; assert on removed lists and file state |
| agent-pipeline/tools/tests/test_ci_drift.py | keep | CI command drift against gates and ignore words | 8 tests read; assert on drift lists |
| agent-pipeline/tools/tests/test_ci_poll.py | keep | merge waits for CI and times out on configured limit | 7 tests read; mutation: checks_timeout ignores cfg in pipeline/pr_checks.py, test_timeout_and_interval_come_from_configuration and 2 timeout tests red, reverted |
| agent-pipeline/tools/tests/test_ci_poll_wait.py | keep | poll wait with injected clock and deadline | 8 tests read; assert on recorded sleeps and outcome |
| agent-pipeline/tools/tests/test_cite_check.py | keep | cite check finds wrong, missing and out-of-range cites | 14 tests read; assert on problem messages |
| agent-pipeline/tools/tests/test_cite_named.py | keep | cite messages name the missing file or symbol | 3 tests read; assert on message |
| agent-pipeline/tools/tests/test_classify.py | keep | failure classification per signal | 13 tests read; assert on class per case |
| agent-pipeline/tools/tests/test_claude_args_dir.py | keep | claude args use the run dir for allow patterns | 5 tests read; assert on args |
| agent-pipeline/tools/tests/test_claude_flags.py | keep | tuned flags per agent and env override strip | 6 tests read; assert on args lists |
| agent-pipeline/tools/tests/test_claude_md_sync.py | keep | CLAUDE.md include and duplicate-rule checks | 7 tests read by name; assert on sync result |
| agent-pipeline/tools/tests/test_claude_pgid.py | keep | pgid record failure kills the session | 4 tests read; assert on kill calls and file content |
| agent-pipeline/tools/tests/test_claude_run.py | keep | session run, timeouts, wait and reset parsing | 27 tests read by name; assert on returned results |
| agent-pipeline/tools/tests/test_claude_signals.py | keep | stop signals and pgid file handling | 7 tests read by name; assert on state after signal |
| agent-pipeline/tools/tests/test_claude_transcript_counts.py | keep | tool counts from transcript, unsafe session ids give empty | 3 tests read; assert on counts |
| agent-pipeline/tools/tests/test_cleanup.py | keep | cleanup removes done folders | 7 tests read; behavioural on real git worktrees and temp dirs, no weak pin; names true; cleanup via addCleanup and tracked_mkdtemp |
| agent-pipeline/tools/tests/test_cleanup_branches.py | keep | merged branches deleted, unmerged and live kept | 9 tests read by name; assert on branch state |
| agent-pipeline/tools/tests/test_cli_orch_wt_guard.py | keep | orch retry and skip refused inside job worktree | 6 tests read; assert on refusal and no-refusal cases |
| agent-pipeline/tools/tests/test_cmd_guard.py | keep | command guard rules (64 tests) | 64 tests read by name and assert; decisions from real cmd_guard.verdict; weak pin test_default_flags_allow_cd (DEFAULT_FLAGS text); mutation: "cd *" removed from pipeline/configuration/flags.py, test_default_flags_allow_cd and test_quoted_snip_compound_shapes_allowed red, reverted |
| agent-pipeline/tools/tests/test_cmd_guard_cdgit.py | keep | cd-git deny and rewrite rules | 11 tests read by name; assert on deny and rewrite output |
