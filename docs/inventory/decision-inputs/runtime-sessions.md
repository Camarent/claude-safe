# Runtime decisions: sessions, providers, drivers

Text decisions (regex, string prefix or suffix tests) in session, provider and driver code. Each row changes a route, verdict, dispatch, retry, gate or merge, or is a keep row (parsing of a tool's own output, or a field that changes no result).

| path:line | symbol | kind | decides | field | phase | status |
|---|---|---|---|---|---|---|
| agent-pipeline/tools/pipeline/claude.py:137 | report_done | string | a dispatch report counts as done when its first line is a VERDICT line | none: first line VERDICT check of the dispatch report file; the required first line | - | keep |
| agent-pipeline/tools/pipeline/claude.py:420 | limit_wait | regex | a session result is a usage limit, so the run waits | session result text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/claude.py:404 | _absolute_wait | regex | parses the absolute reset clock of the usage notice the claude tool prints | none: parses the absolute reset clock of the usage notice the claude tool prints | - | keep |
| agent-pipeline/tools/pipeline/claude.py:396 | _relative_s | regex | parses the relative reset duration of the usage notice the claude tool prints | none: parses the relative reset duration of the usage notice the claude tool prints | - | keep |
| agent-pipeline/tools/pipeline/driver.py:155 | _run_script | string | a gate command runs as a script (SCRIPT_PREFIX) or not | gate command text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/driver.py:200 | _report_text | string | the VERDICT line of a long script output is kept when the output is elided | none: first stdout line of a script output kept when elided; a tool's own output | - | keep |
| agent-pipeline/tools/pipeline/driver.py:224 | _auditor_turns | string | the auditor turn cap is the escalate cap when the dispatch result ends with the escalate suffix | dispatch result text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/driver.py:295 | output_env | string | an output path outside the main work dir is refused | output path | 02-event-cause | open |
| agent-pipeline/tools/pipeline/driver.py:329 | session_end_reason | regex | the reason a session ended without report: claude exit code | session result text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/driver_probe.py:16 | other_driver | string | a stage belongs to another driver and is skipped | stage name | 02-event-cause | open |
| agent-pipeline/tools/pipeline/driver_reexec.py:24 | _under_tools | string | a path under the pipeline tools folder triggers a re-exec | path | 02-event-cause | open |
| agent-pipeline/tools/pipeline/provider_vibe.py:200 | _journal | string | a stop notice in the vibe journal ends the run as blocked | journal notice message | 02-event-cause | open |
| agent-pipeline/tools/pipeline/provider_vibe.py:211 | _with_journal | string | the final answer that starts with the blocked mark makes the run blocked | final answer text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/provider_vibe.py:220 | _is_transient | regex | a vibe failure is transient and reruns | vibe error text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/provider_vibe.py:228 | failure_kind | string | the failure kind of a clean failure, by error prefix | vibe error text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/provider_vibe.py:266 | _result | regex | counts lp calls for the run record; no route, verdict or retry depends on it | none: counts lp calls for the run record; no route, verdict or retry depends on it | - | keep |
| agent-pipeline/tools/pipeline/provider_vibe.py:364 | _early_result | string | a stop hook blocked answer ends the vibe run early | answer text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/provider_vibe.py:379 | _report_failure | regex | a report with no VERDICT line becomes a no-verdict failure | none: no-VERDICT failure check of a vibe report file; the required VERDICT line | - | keep |
| agent-pipeline/tools/pipeline/routed_session.py:41 | _escalate_report | string | a vibe blocked or turn-cap result becomes an ESCALATE report | none: error text of a vibe stop becomes an ESCALATE report; a failure text, not a mark | - | keep |
| agent-pipeline/tools/pipeline/cli_retry.py:18 | _next_retry_id | regex | the next retry number of a step | retry event ids | 02-event-cause | open |
| agent-pipeline/tools/pipeline/verify_retry.py:35 | verify_step | regex | the next retry number of a verify step | retry event ids | 02-event-cause | open |
| agent-pipeline/tools/pipeline/classify.py:22 | env_failure | regex | a failed test run is an environment failure, not a code failure | test output | 02-event-cause | open |
| agent-pipeline/tools/pipeline/classify.py:31 | classify_test_run | regex | an infra marker (cannot run, exit 126 or 127) classes the test run | test output | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_guard.py:199 | _is_report | regex | a changed file is a report, so its write is allowed | file basename | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_guard.py:209 | report_verdict_ok | string | a report whose first line starts with VERDICT passes the verdict check | none: first line VERDICT check of the report file; the required first line | - | keep |
| agent-pipeline/tools/pipeline/vibe_guard.py:213 | _allowed | string | a changed path is inside an allowed path | changed path | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_guard.py:225 | _claude_folder | string | a path inside the pipeline source folder is refused | path | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_guard.py:70 | frontmatter_tools | string | reads the tools line of a role file the pipeline writes itself; no verdict changes | none: reads the tools line of a role file the pipeline writes itself; no verdict changes | - | keep |
| agent-pipeline/tools/pipeline/vibe_confine.py:162 | _operand_inside | regex | a glob or brace operand is not checked as a literal path | command operand | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine.py:175 | _grep_tree_inside | string | a recursive grep flag makes the tree read checked | grep argv words | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine.py:185 | _ls_recursive | regex | an ls recursive flag makes the tree read checked | ls argv | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine.py:195 | _ls_paths | string | options are dropped so only ls operands are checked | ls argv | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine.py:202 | _find_paths | string | the find start paths are the ones checked | find argv | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine.py:210 | _follows_links | string | a find link-following option makes the tree read checked | find argv | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine.py:258 | _cd_dir | regex | a cd segment target is parsed and a glob or ~ or $ target is refused | cd segment | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine.py:275 | _segment_cwds | regex | a command segment is a shell dir command, so its cwd is tracked | command segment | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine.py:302 | _cd_target | regex | a cd target with a redirect word is not the target | cd argv | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine.py:349 | _brace_read_reason | regex | a recursive read with a brace list is denied | command text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine.py:357 | _redirect_reason | regex | each redirect target is checked against the worktree | command text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine.py:142 | _write_reason | string | a path starting with ~ or $ is refused as unexpanded | path | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine.py:446 | _report_arg | string | parses the hook argv the pipeline writes itself; no verdict changes | none: parses the hook argv the pipeline writes itself; no verdict changes | - | keep |
| agent-pipeline/tools/pipeline/vibe_confine.py:452 | _read_arg | string | parses the hook argv the pipeline writes itself; no verdict changes | none: parses the hook argv the pipeline writes itself; no verdict changes | - | keep |
| agent-pipeline/tools/pipeline/vibe_confine_rules.py:101 | _without_redirect_words | regex | a redirect word is removed from the argv before the operand check | argv word | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine_rules.py:112 | _plain_redirects | regex | a quoted redirect word is unquoted so the same verdict applies | command text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine_rules.py:119 | _relative_redirect_reason | regex | a redirect target is refused when it is relative | command segment | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine_rules.py:135 | _writes_in_place | string | an in-place flag makes the command a write | argv words | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine_rules.py:147 | _first_relative_operand | regex | the first relative operand is checked for a write | argv words | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine_rules.py:172 | _runner_reason | regex | a test runner not wrapped by the qrun wrapper is refused | command head | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine_rules.py:182 | _under | string | a path under the base is allowed | path | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine_rules.py:199 | _grep_parts | regex | a grep recursive option makes the tree read checked | grep argv word | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine_rules.py:220 | _without_recursion | string | a long option is dropped before the grep operand check | grep word | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine_rules.py:233 | _all_files | regex | a glob operand is expanded before the check | operand | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_confine_rules.py:299 | _cd_to_cwd | regex | a cd segment to the cwd is allowed | segment | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_git.py:178 | split_with_separators | regex | segment cut points for the git check | command text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_git.py:207 | argv_of | regex | an env assignment word is skipped before the argv | raw segment word | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_git.py:212 | argv_of | string | an env split option is read as the argv | raw segment word | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_git.py:241 | shell_c_body | regex | the body of a shell -c call is checked | argv word | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_git.py:256 | _git_sub_index | string | the first non-option word is the git subcommand | argv word | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_git.py:275 | _config_positionals | string | an option is skipped to find git config positionals | args word | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_git.py:297 | _config_alias_write | string | a git config alias write is refused | positional name | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_git.py:319 | env_config_reason | regex | a GIT_CONFIG env assignment is refused | command word | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_git.py:341 | _git_config_names | string | a -c option name is read as a git config name | argv word | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_git.py:353 | git_reason | string | a git alias config name is refused | config names | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_outputs.py:29 | spelled_refusal | string | an output path under the work dir is refused | output path | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_outputs.py:43 | protected_output | regex | an output name is protected and refused | output name | 02-event-cause | open |
| agent-pipeline/tools/pipeline/vibe_outputs.py:48 | outputs_arg | string | parses the output argv the pipeline writes itself; no verdict changes | none: parses the output argv the pipeline writes itself; no verdict changes | - | keep |
| agent-pipeline/tools/pipeline/vibe_log.py:99 | rule_of | regex | replaces path parts for the log key; no route changes | none: replaces path parts for the log key; no route changes | - | keep |
| agent-pipeline/tools/pipeline/cli_wave_ask.py:31 | _is_detail | regex | an ask line is a detail line of a step cause | ask line | 02-event-cause | open |
| agent-pipeline/tools/pipeline/cli_wave_ask.py:49 | _ask_groups | regex | asks are grouped by step and cause | ask line | 02-event-cause | open |
| agent-pipeline/tools/pipeline/cli_wave_ask.py:79 | _ask_tail | regex | a report file named in the ask is the one shown | none: ask line names the report file to show; a file pointer, not a route | - | keep |
| agent-pipeline/tools/pipeline/cli_wave_ask.py:101 | _ask_text | regex | a suggested retry command is shown from the ask | ask line | 02-event-cause | open |
| agent-pipeline/tools/pipeline/cli_wave_status.py:71 | _task_waves | regex | the wave graph line of the tasks file is read | none: reads a named header line | - | keep |
| agent-pipeline/tools/pipeline/cli_wave_status.py:38 | _MERGE_STEP | regex | a merge step id is not a stage task | step id | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_fields.py:18 | escalate_reason | regex | an ESCALATE line gives the step reason | none: record-time ESCALATE reader; text_marks stores its result as the escalate_reason mark | - | keep |
| agent-pipeline/tools/pipeline/steps_fields.py:28 | task_type_field | regex | a Type or Kind header routes the task type | none: reads a named header line | - | keep |
| agent-pipeline/tools/pipeline/steps_phase.py:39 | _only_docs_since | regex | a sha that is not a commit sha is refused | sha text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/remit_split.py:50 | out_of_remit_split | regex | a severe line is out of remit | none: severity of a finding line; a finding-text split, not a verdict or mark | - | keep |
| agent-pipeline/tools/pipeline/remit_split.py:66 | roadmap_split | regex | a line without a severe mark is roadmap | none: severity of a finding line; a finding-text split, not a verdict or mark | - | keep |
| agent-pipeline/tools/pipeline/remit_split.py:82 | older_split | regex | a severe line ends the older split | none: severity of a finding line; a finding-text split, not a verdict or mark | - | keep |
| agent-pipeline/tools/pipeline/requests.py:37 | _invalid_reason | regex | an agent name that is not a lowercase slug is invalid | agent name | 02-event-cause | open |
| agent-pipeline/tools/pipeline/requests.py:45 | _invalid_reason | string | a path outside the work dir is invalid | path | 02-event-cause | open |
| agent-pipeline/tools/pipeline/tasks.py:15 | _task_row | regex | parses task rows from the planner's own table format | none: parses task rows from the planner's own table format | - | keep |
| agent-pipeline/tools/pipeline/tasks.py:119 | parse_flags | regex | task flags route the high-risk path | none: reads a named header line | - | keep |
| agent-pipeline/tools/pipeline/tasks.py:43 | _graph_order | regex | parses the wave graph of the planner's own tasks file | none: parses the wave graph of the planner's own tasks file | - | keep |
| agent-pipeline/tools/pipeline/briefs_leads.py:63 | _unique_leads | regex | a lead line is a file and line cite | none: parses paths, symbols, counts or commands, not a task fact | - | keep |
| agent-pipeline/tools/pipeline/briefs_leads.py:56 | slice_chars | regex | a pattern header selects the lead slice size | none: reads a named header line | - | keep |
| agent-pipeline/tools/pipeline/briefs_notes.py:43 | pattern_header_note | regex | a Pattern header adds the test note | none: reads a named header line | - | keep |
| agent-pipeline/tools/pipeline/briefs_notes.py:195 | db_start_note | string | a DB start line adds the DB note | none: parses paths, symbols, counts or commands, not a task fact | - | keep |
| agent-pipeline/tools/pipeline/briefs_notes.py:222 | complexity_note | regex | a CCN word adds the complexity note | none: mistake check on prose, a declared value would switch it off | - | keep |
| agent-pipeline/tools/pipeline/briefs_notes.py:283 | docs_written | regex | a docs path in the task prose marks the docs write | none: parses paths, symbols, counts or commands, not a task fact | - | keep |
| agent-pipeline/tools/pipeline/briefs_notes.py:297 | stage_has_docs_task | regex | a task file name marks a stage docs task | none: parses paths, symbols, counts or commands, not a task fact | - | keep |
| agent-pipeline/tools/pipeline/briefs_notes.py:310 | mutation_note | regex | a mutation word in the Done line asks a mutation report | none: mistake check on prose, a declared value would switch it off | - | keep |
| agent-pipeline/tools/pipeline/util.py:52 | work_subdir | string | a report file goes to the report folder | file basename | 02-event-cause | open |
| agent-pipeline/tools/pipeline/util.py:147 | strip_qrun_prefix | string | the qrun prefix is stripped from a gate command | command text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/util.py:105 | scan_json | regex | parses JSON objects from tool output | none: parses JSON objects from tool output | - | keep |
| agent-pipeline/tools/pipeline/util.py:118 | first_json_obj | regex | parses the first JSON object from tool output | none: parses the first JSON object from tool output | - | keep |
| agent-pipeline/tools/pipeline/qrun_chain.py:12 | SUBSTITUTION | regex | a command substitution makes the qrun chain unsafe | command text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/qrun_chain.py:13 | REDIRECT | regex | a redirect makes a read-only tail unsafe | command text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/qrun_chain.py:54 | strip_prefix | string | a qrun head wrapper or option is stripped | command word | 02-event-cause | open |
| agent-pipeline/tools/pipeline/qrun_chain.py:11 | QRUN_HEAD | regex | the head of a qrun call is recognised | command head | 02-event-cause | open |
| agent-pipeline/tools/pipeline/lp_share.py:40 | _segment_kind | regex | counts lp use for the share report; no route changes | none: counts lp use for the share report; no route changes | - | keep |
| agent-pipeline/tools/pipeline/lp_share.py:68 | classify | regex | counts lp use for the share report; no route changes | none: counts lp use for the share report; no route changes | - | keep |
| agent-pipeline/tools/pipeline/affected.py:102 | importers | regex | a test file name is selected as an affected test | test file name | 02-event-cause | open |
| agent-pipeline/tools/pipeline/affected.py:43 | runs_ptest | string | a test command runs the ptest script | command tokens | 02-event-cause | open |
| agent-pipeline/tools/pipeline/audit_sec.py:15 | _is_test_path | regex | a path is a test file, not security code | file path | 02-event-cause | open |
| agent-pipeline/tools/pipeline/audit_sec.py:34 | _risky_hunk_line | regex | a diff line is a risky security line | diff line | 02-event-cause | open |
| agent-pipeline/tools/pipeline/audit_web_phases.py:48 | _has_ux_block | regex | a ux block exists in the audit for a ui stage | audit text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/dev_gate_audit.py:46 | _full_cmd_of | regex | a gate command matches a full command | command text | 02-event-cause | open |
| agent-pipeline/tools/pipeline/extra_tools.py:31 | rows | string | a tool row is accepted only with an ACCEPT verdict | tool row | 02-event-cause | open |
| agent-pipeline/tools/pipeline/generated.py:23 | is_generated | regex | a file with a generated marker in its head is skipped by audits | file head | 02-event-cause | open |
| agent-pipeline/tools/pipeline/fixer_hook.py:311 | stage_of | string | a stage argument not starting with a dash is the stage name | hook argv | 02-event-cause | open |
| agent-pipeline/tools/pipeline/stagedir.py:35 | stage_root | regex | a stage name is refused unless it matches the stage pattern | stage name | 02-event-cause | open |
| agent-pipeline/tools/pipeline/stage_recall.py:30 | covered | string | a file is covered by a recall pattern | file path | 02-event-cause | open |
| agent-pipeline/tools/pipeline/shellwords.py:25 | short_flag | string | an argument starting with a dash is a flag | argument | 02-event-cause | open |
| agent-pipeline/tools/pipeline/lead_context.py:15 | project_dir | regex | encodes a path into a folder name; no verdict changes | none: encodes a path into a folder name; no verdict changes | - | keep |
| agent-pipeline/tools/pipeline/cli_feature.py:88 | repo_phase | string | maps phase paths to repo-relative names; no verdict changes | none: maps phase paths to repo-relative names; no verdict changes | - | keep |
| agent-pipeline/tools/pipeline/extra_tools.py:194 | outdated | regex | parses the version text of a tool's own output | none: parses the version text of a tool's own output | - | keep |
| agent-pipeline/tools/pipeline/tool_probe.py:16 | TOKEN | regex | parses version tokens of a tool's own output | none: parses version tokens of a tool's own output | - | keep |
| agent-pipeline/tools/pipeline/ux_flows.py:16 | variables | regex | a UX-VARS line in the tasks file is read | none: reads a named header line | - | keep |

Scanned: agent-pipeline/tools/pipeline/affected.py, agent-pipeline/tools/pipeline/audit_sec.py, agent-pipeline/tools/pipeline/audit_web_phases.py, agent-pipeline/tools/pipeline/briefs_leads.py, agent-pipeline/tools/pipeline/briefs_notes.py, agent-pipeline/tools/pipeline/cli_feature.py, agent-pipeline/tools/pipeline/cli_retry.py, agent-pipeline/tools/pipeline/cli_wave_ask.py, agent-pipeline/tools/pipeline/cli_wave_status.py, agent-pipeline/tools/pipeline/classify.py, agent-pipeline/tools/pipeline/claude.py, agent-pipeline/tools/pipeline/cmdindex.py, agent-pipeline/tools/pipeline/dev_gate_audit.py, agent-pipeline/tools/pipeline/driver.py, agent-pipeline/tools/pipeline/driver_probe.py, agent-pipeline/tools/pipeline/driver_reexec.py, agent-pipeline/tools/pipeline/extra_tools.py, agent-pipeline/tools/pipeline/fixer_hook.py, agent-pipeline/tools/pipeline/generated.py, agent-pipeline/tools/pipeline/lead_context.py, agent-pipeline/tools/pipeline/lp_share.py, agent-pipeline/tools/pipeline/provider_vibe.py, agent-pipeline/tools/pipeline/providers.py, agent-pipeline/tools/pipeline/qrun_chain.py, agent-pipeline/tools/pipeline/remit_split.py, agent-pipeline/tools/pipeline/requests.py, agent-pipeline/tools/pipeline/routed_session.py, agent-pipeline/tools/pipeline/shellwords.py, agent-pipeline/tools/pipeline/stage_recall.py, agent-pipeline/tools/pipeline/stagedir.py, agent-pipeline/tools/pipeline/steps_fields.py, agent-pipeline/tools/pipeline/steps_phase.py, agent-pipeline/tools/pipeline/tasks.py, agent-pipeline/tools/pipeline/tool_probe.py, agent-pipeline/tools/pipeline/util.py, agent-pipeline/tools/pipeline/ux_flows.py, agent-pipeline/tools/pipeline/verify_retry.py, agent-pipeline/tools/pipeline/vibe_confine.py, agent-pipeline/tools/pipeline/vibe_confine_rules.py, agent-pipeline/tools/pipeline/vibe_git.py, agent-pipeline/tools/pipeline/vibe_guard.py, agent-pipeline/tools/pipeline/vibe_log.py, agent-pipeline/tools/pipeline/vibe_outputs.py, agent-pipeline/tools/pipeline/vibe_prompt.py, agent-pipeline/tools/pipeline/session.py, agent-pipeline/tools/pipeline/session_procs.py, agent-pipeline/tools/pipeline/claude_proc.py, agent-pipeline/tools/pipeline/run.py, agent-pipeline/tools/pipeline/cli_wave.py
