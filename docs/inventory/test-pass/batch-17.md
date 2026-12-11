# Per-file pass: batch 17

Scope: the files under "## batch 17" in batches.md (34 files).
Method: every test's assert, setup and cleanup lines were read (def/assert/patch/cleanup extract per file). A test is weak when its only check is negative (None, empty, not called) or an OR of asserts. Each weak test got one mutation on the production line it names; the mutation was reverted and the diff checked clean. Mutation labels: M1-M10 below.

Mutations: M1 flags.webtest_tools_missing returns need always; M2 flags need falls back to default prefixes; M3 launcher_guard.check drops the launcher-unset return; M4 launcher_guard.check drops the auto-flag return; M5 worktrees.job_info drops the worktrees-off return; M6 worktree_setup._run_setup calls remove on empty steps; M7 write_guard.main prints on no-worktree env; M8 worktree_marks._dirty drops the link/untracked filter; M9 worktree_merge._predicted drops the suffix clause; M10 plan_check_publish.ux_flows_findings drops the no-path return.

| path | verdict | reason | tests-checked |
| --- | --- | --- | --- |
| agent-pipeline/tools/tests/test_wave_order.py | keep | groups, order and input-mutation asserts on real output; pure functions, no cleanup needed | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_wave_preflight.py | keep | launcher guard refusals checked on value and output | test_no_launcher_key_means_no_guard M3 killed; test_auto_flags_in_env_let_the_run_go_on M4 killed; both reverted |
| agent-pipeline/tools/tests/test_wave_recover.py | keep | rerun limit and group kill asserted on counts and exit codes | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_wave_residue.py | keep | residue reset asserted on git status and file content | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_wave_resume_merged_pr.py | keep | close-out asserted on rc, output and gh call args | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_wave_run_no_tasks.py | keep | plan-only and no-task exits asserted on rc and output | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_wave_stale_sessions.py | keep | killpg paths asserted on call args and count | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_webtest_batches.py | keep | batch and recheck flow asserted on step ids and prompts | test_nothing_without_the_key M10 killed; reverted |
| agent-pipeline/tools/tests/test_webtest_build.py | keep | set and unset key asserted on brief text and note | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_webtest_report.py | keep | report write and HEAD staleness asserted on file text and results | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_webtest_report_brief.py | keep | brief carries SHA and git-failure note asserted on text | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_webtest_report_step.py | keep | stale-HEAD block asserted on action and message | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_webtest_skip.py | keep | availability and note placement asserted on values | test_default_is_available M1 killed; test_empty_requirement_switches_the_check_off M2 killed; both reverted |
| agent-pipeline/tools/tests/test_work_branch_lifecycle.py | keep | branch creation and head asserted via git | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_work_path.py | keep | subdir and fallback paths asserted by value | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_workflow_pins.py | keep | SHA pins asserted on parsed workflow values; no temp state | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_worktree_manifest.py | keep | atomic write, failed add and old-git error asserted on manifest and messages | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_worktree_merge_partial.py | keep | conflict naming and unmerged checks asserted on messages and files | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_worktree_mode.py | keep | committed modes asserted on git index values; test_mode_path_not_in_commit_is_ignored checks a positive mode (100644) | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_worktree_names.py | keep | name list checked for importability and count; pure, no temp state | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_worktree_nested_ignored.py | keep | stray and real nested repos asserted on returned lists | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_worktree_refresh.py | keep | rebase abort and squash-merge replay asserted on calls and files | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_worktree_refresh_applied.py | keep | applied commits not replayed, asserted on rebased lists and heads | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_worktree_regen_setup.py | keep | per-command timing and failure log asserted on event fields | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_worktree_setup.py | keep | empty command list does nothing: test_no_commands_does_nothing M6 killed; reverted | all tests read; weak test M6 only |
| agent-pipeline/tools/tests/test_worktree_subject.py | change | test_predicted_suffix_needs_a_directory_part had an OR assert: the suffix clause M9 survived; split into three asserts, one matching only through the suffix rule; M9 now killed, reverted | all tests read; test_predicted_suffix_needs_a_directory_part M9 killed after edit |
| agent-pipeline/tools/tests/test_worktrees_bridge.py | keep | job_info off without flag: test_off_without_flag M5 killed (by error); reverted | all tests read; weak test M5 only |
| agent-pipeline/tools/tests/test_write_guard.py | keep | no-env path: test_no_env_does_nothing M7 killed; reverted | all tests read; weak test M7 only |
| agent-pipeline/tools/tests/test_wt.py | keep | node_modules link and tracked pipeline file: test_node_modules_symlink_is_not_dirty_even_with_a_dir_ignore and test_tracked_pipeline_file_as_first_dirty_line_is_not_blamed both killed by M8; reverted | all tests read; two weak tests, one shared mutation M8 |
| agent-pipeline/tools/tests/test_wt_commit_exec_bit.py | keep | exec bit asserted on committed modes | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_wt_commit_no_index.py | keep | stale index not committed, asserted on committed files and index text | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_wt_commit_noworktree.py | keep | exit codes and output asserted | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_wt_git_error.py | keep | git error text and guard decisions asserted on output | all tests read; none weak; no mutation |
| agent-pipeline/tools/tests/test_wt_merge_lock.py | keep | lock holder states asserted on merge result and message | all tests read; none weak; no mutation |
