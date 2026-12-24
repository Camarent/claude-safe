# Runtime decisions in tools outside the pipeline package

Scope: top-level scripts of `agent-pipeline/tools` (brieflint excluded), and the `audit`, `localmodel`, `retro` and `search` folders; tests excluded. Command guards and tool-output parsing are keep rows.

| path:line | symbol | kind | decides | field | phase | status |
|---|---|---|---|---|---|---|
| agent-pipeline/tools/localmodel/escalation_gate.py:69 | security_escalation | regex | sends an ESCALATE to Sonnet without the judge | none: ESCALATE line of a failure report checked against risk words; the Sonnet route without the judge | - | keep |
| agent-pipeline/tools/ops_steps.py:45 | KEEP_REPORT_RE | regex | keeps or deletes a report file on stage cleanup | none: first line of a report file for stage cleanup; the tool's own output | - | keep |
| agent-pipeline/tools/ops_steps.py:49 | PUBLIC_MARK_RE | regex | decides the repo is public, which applies the publish rule | none: reads a named header line | - | keep |
| agent-pipeline/tools/research_apply.py:23 | VERDICT_PREFIX | string | picks the verdict line that is dropped from a scout report body | none: VERDICT line dropped from a scout report body; a text filter, not a route | - | keep |
| agent-pipeline/tools/audit/taskgates.py:287 | _stamp_green | string | writes the green stamp when the report starts with VERDICT: DONE | none: green stamp on a VERDICT: DONE first line; the required first line check | - | keep |
| agent-pipeline/tools/audit/taskgates.py:323 | run | string | marks the task green when the report starts with VERDICT: DONE | none: task marked green on a VERDICT: DONE first line; the required first line check | - | keep |
| agent-pipeline/tools/audit/audit_run.py:23 | BLOCK | regex | selects the audit-tools commands to run | none: parses paths, symbols, counts or commands, not a task fact | - | keep |
| agent-pipeline/tools/model_guard.py:22 | REASON_LINE | regex | allows a Haiku dispatch only with a MODEL-REASON line | none: guard on the Agent call prompt text | - | keep |
| agent-pipeline/tools/model_guard.py:23 | HAIKU_ID | regex | decides a model name is Haiku | none: guard on the Agent call model field | - | keep |
| agent-pipeline/tools/cmd_guard.py:137 | SHELL_C | regex | finds the quoted body of a shell -c command | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:162 | SERVE_HEAD | regex | blocks a foreground http.server start | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:176 | OPERATORS | regex | splits a command into segments at shell operators | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:265 | UNSAFE_DIR | regex | refuses a cd target the git -C rewrite cannot carry | none: command guard on the cd target text | - | keep |
| agent-pipeline/tools/cmd_guard.py:268 | BENIGN_REDIRECT | regex | lets a harmless fd redirect pass the command guard | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard_rules.py:15 | BUSY_LOOP | regex | blocks a busy wait loop in a Bash command | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:95 | GIT_REDIRECT_CONFIG | regex | blocks git config that moves the worktree | none: command guard on the git argv | - | keep |
| agent-pipeline/tools/review_guard_rules.py:101 | GIT_EXPORT | regex | blocks an export of a GIT_ variable | none: command guard on the shell command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:102 | GIT_ENV | regex | blocks a GIT_ variable prefix on a command | none: command guard on the shell word | - | keep |
| agent-pipeline/tools/review_guard_rules.py:104 | REDIRECT | regex | finds the target of a shell redirect | none: command guard on the shell word | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:56 | SED_WRITE_RE | regex | blocks a sed script that writes files | none: command guard on the sed script text | - | keep |
| agent-pipeline/tools/localmodel/prereview.py:41 | QUOTE_RE | regex | reads a cited file:line from the local model output | none: parses the local model's own output format | - | keep |
| agent-pipeline/tools/localmodel/prereview.py:83 | decide | string | maps the lp review exit code and output to pass, fail or skip | none: parses the lp review tool's own output | - | keep |
| agent-pipeline/tools/localmodel/prereview.py:190 | haiku_review | string | reads the verdict word from the model reply | none: parses the model's own reply format | - | keep |
| agent-pipeline/tools/audit/gate_tail.py:7 | _FAIL | regex | keeps gate output lines that name a failure | none: tool-output parsing of the gate output | - | keep |
| agent-pipeline/tools/audit/final_check.py:123 | _fetch_failed | string | reads a fetch failure from gate output | none: tool-output parsing of the gate output | - | keep |
| agent-pipeline/tools/audit/final_check.py:172 | not_started | string | reads a gate that could not start from its result text | none: tool-output parsing of the gate result text | - | keep |
| agent-pipeline/tools/audit/final_check.py:267 | _is_warning | regex | accepts a known warning line in gate output | none: tool-output parsing of the gate output | - | keep |
| agent-pipeline/tools/audit/final_check.py:370 | failing_ids | regex | reads failing test ids from gate output | none: tool-output parsing of the gate output | - | keep |
| agent-pipeline/tools/audit/audit_run.py:24 | MISSING | regex | reads a missing-tool message from command output | none: tool-output parsing of command output | - | keep |
| agent-pipeline/tools/retro/block_causes.py:14 | CAUSE_PATTERNS | regex | classifies a block reason into a cause for the retro | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/block_causes.py:18 | PLAN_GAP_RE | regex | reads the plan gap kind for the retro | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/denials.py:18 | DENY_RE | regex | counts a denial message for the retro | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/feature_retro.py:30 | SIGNAL_RE | regex | reads a RETRO signal line for the retro | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/session_scan.py:14 | LP_RE | string | counts search tool calls in a session for the retro | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/incidents.py:37 | _HEADER_RE | regex | reads file names from a patch header for the retro | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro_lessons_check.py:17 | TOTALS_RE | regex | checks the totals line of the retro lessons file | none: format check of the retro lessons file | - | keep |
| agent-pipeline/tools/docs_links.py:16 | LINK | regex | finds markdown links in docs | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/search/lsp.py:94 | DECL | regex | finds declaration names for a symbol lookup | none: navigation lookup, changes no route | - | keep |
| agent-pipeline/tools/localmodel/agent_files.py:69 | PATH_RE | regex | picks file names from a model brief for context | none: context selection, changes no route | - | keep |
| agent-pipeline/tools/testrun.py:288 | slots_of | regex | sends a task to the heavy gate slots | none: reads a named header line | - | keep |
| agent-pipeline/tools/testrun.py:100 | _test_cmds | regex | picks the Test lines the dev runs or the lead runs | none: reads a named header line | - | keep |
| agent-pipeline/tools/testrun.py:110 | lead_lines | regex | strips the lead-verified marker, so the driver runs that Test line as written | none: reads a named header line | - | keep |
| agent-pipeline/tools/testrun.py:115 | and_parts | regex | cuts a Test line at each && into the parts run one by one | none: command parse of the Test line shell chain operators | - | keep |
| agent-pipeline/tools/pipeline/changed_select.py:38 | _argv_selectors | regex | picks the test-file arguments of a Test line for the affected run | none: parses paths, symbols, counts or commands, not a task fact | - | keep |
| agent-pipeline/tools/pipeline/changed_select.py:43 | _shell_argv | regex | blocks a test-file argument from a shell-string runner | none: command guard on the Test line argv | - | keep |
| agent-pipeline/tools/pipeline/changed_select.py:75 | _changed_test_files | regex | picks the changed test files the job diff runs | none: name filter on git diff output | - | keep |
| agent-pipeline/tools/pipeline/changed_select.py:125 | _imported_by_changes | regex | decides whether a changed file imports a missing module, so BLOCKED or FAIL | none: reads import lines of changed Python source, code not prose | - | keep |
| agent-pipeline/tools/pipeline/changed_select.py:153 | _red_verdict | regex | picks BLOCKED or FAIL for a red Test line from its output | none: parses the test run's own output (missing-module message) | - | keep |
| agent-pipeline/tools/pipeline/empty_tests.py:237 | _empty_test_findings | regex | picks the test files the empty-test check reads, and the FAIL it gives | none: file-name filter on git diff output and test source code | - | keep |
| agent-pipeline/tools/commit.py:18 | SUBJECT_RE | regex | accepts or refuses a commit subject | none: format check of the commit subject passed as an argument | - | keep |
| agent-pipeline/tools/audit/audit_run.py:25 | REQUIRED_VAR | regex | refuses a tool command whose required variable is unset | none: command text parsing, not prose | - | keep |
| agent-pipeline/tools/audit/audit_run.py:146 | SUPPRESSION | regex | which added lines are suppression findings | none: source code of added diff lines, not prose | - | keep |
| agent-pipeline/tools/audit/audit_run.py:113 | _parsed | regex | whether a tool is reported missing | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_run.py:167 | _print_result | string | how an unknown parser result prints | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_run.py:207 | _tool_problem | string | which tool status is a problem | none: status words the script writes | - | keep |
| agent-pipeline/tools/audit/audit_parsers.py:35 | json_lines | string | which output lines are JSON | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_parsers.py:39 | clippy | string | which clippy messages are findings | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_parsers.py:64 | cargo_deny | string | which deny records are findings | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_parsers.py:75 | machete | regex | unused dependency lines | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_parsers.py:91 | knip | string | which knip items are findings | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_parsers.py:142 | vulture | regex | dead code lines | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_parsers.py:163 | cppcheck | regex | cppcheck finding lines | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_parsers.py:173 | clang_tidy | regex | clang-tidy finding lines | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_parsers.py:183 | lizard | regex | lizard warning lines | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_parsers.py:202 | node_cov | regex | coverage totals line | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_enrich.py:51 | refs | string | whether a reference result is only a word match | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/audit_enrich.py:68 | _check_of | string | which check text a finding gets | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/gate_tail.py:8 | _WARN | regex | which gate output lines are warnings | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/qualityrun.py:94 | run_audit | regex | which findings file the audit run wrote | none: tool-output parsing | - | keep |
| agent-pipeline/tools/audit/swallow_scan.py:92 | scan_tree | string | which files are scanned for swallowed errors | none: file name suffix | - | keep |
| agent-pipeline/tools/audit/taskgates.py:103 | _collision_file | regex | which test file a red output names | none: tool-output parsing | - | keep |
| agent-pipeline/tools/cmd_guard.py:163 | SERVE_BIND | regex | whether a http.server start binds loopback | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:269 | REDIRECT_SUBST | regex | whether a segment redirects or substitutes | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:140 | shell_c_bodies | regex | bodies of shell -c calls | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:151 | unquoted_segments | regex | command segments outside quotes | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:166 | serve_why | regex | why a server start is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:186 | _chain_ok | string | which chain after qrun is allowed | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:224 | git_words | string | git words behind a wrapper | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:234 | in_cwd | regex | whether a cd target is the cwd | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:272 | cwd_dependent | regex | whether a segment depends on the cwd | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:287 | plain_cd | regex | whether a segment is a plain cd | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:298 | git_seg_with_dir | regex | whether a git segment is rewritten with -C | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:352 | _CdScope.git_seg | string | whether a git segment is rewritten | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:317 | _segment_rows | regex | whether a command can be split into segments | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:401 | segments_why | regex | why a command segment is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard.py:457 | check | string | whether a command is allowed or rewritten | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard_rules.py:19 | BUSY_LOOP_QUOTED | regex | blocks a busy loop inside a quoted shell body | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard_rules.py:23 | BUSY_LOOP_HEAD_WAIT | regex | whether a loop head waits | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard_rules.py:26 | parse | string | which words are assignments | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard_rules.py:35 | _quiet_flag | string | whether a grep or sed call is quiet | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard_rules.py:40 | _sed_scripts | string | which words are sed scripts | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard_rules.py:65 | _sed_bad | string | whether a sed call is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard_rules.py:81 | busy_loop_why | regex | why a loop is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/cmd_guard_rules.py:96 | servectl_why | string | why a servectl call is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard.py:146 | mktemp_verdict | string | whether a mktemp call is allowed | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard.py:160 | write_files | string | which files a command writes | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard.py:183 | xargs_denied | string | whether an xargs call is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard.py:193 | head_denied | string | whether a command head is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard.py:198 | _writes_files | string | whether a command writes files | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard.py:203 | writer_verdict | string | whether a writer command is allowed | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard.py:261 | _head_verdict | string | verdict for a command head | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard.py:279 | chain_verdict | regex | verdict for a command chain | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard.py:297 | verdict | string | which tool calls the guard judges | none: tool name of the hook input | - | keep |
| agent-pipeline/tools/review_guard_rules.py:96 | GIT_CMD_CONFIG | regex | git config that runs a command | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:110 | under | string | whether a path is under a root | none: file system paths | - | keep |
| agent-pipeline/tools/review_guard_rules.py:114 | is_report | string | whether a path is a report file | none: report folder layout | - | keep |
| agent-pipeline/tools/review_guard_rules.py:179 | target_ok | regex | whether a write target is allowed | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:189 | report_target | regex | whether a target is a report file | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:200 | moves_git | regex | whether git options move the repository | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:213 | runs_command | string | whether git options run a command | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:229 | git_split | string | where the git subcommand starts | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:241 | config_args | string | how a git config call is read | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:247 | readonly_git | string | whether a git call only reads | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:259 | _readonly_form | string | whether a git form only reads | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:269 | git_allowed | string | whether a git call is allowed | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:276 | git_verdict | string | verdict for a git call | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:290 | redirect_verdict | regex | verdict for a redirect | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:301 | target_dir | string | target folder of a copy | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:313 | cd_target | regex | whether a cd target is allowed | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/review_guard_rules.py:332 | in_scratch | regex | whether a path is in the scratch folder | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:37 | _words | string | which redirects are dropped | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:59 | sed_script_writes | regex | whether a sed script writes | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:64 | _pre_reason | string | whether a command is refused early | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:75 | _is_grep_like | string | whether a command is a grep | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:79 | _pattern_index | string | which argument is the grep pattern | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:86 | _path_reason | string | whether a path argument is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:96 | _git_reason | string | whether a git call is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:104 | _grep_reason | string | whether a grep call is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:112 | _lp_reason | string | whether an lp call is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:118 | _sort_uniq_reason | string | whether sort or uniq is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:131 | _sed_reason | string | whether a sed call is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/localmodel/safeshell.py:140 | _find_reason | string | whether a find call is refused | none: command guard on the Bash command text | - | keep |
| agent-pipeline/tools/model_guard.py:27 | is_haiku | regex | whether a model name is Haiku | none: guard on the Agent call model field | - | keep |
| agent-pipeline/tools/docs_links.py:14 | FENCE | regex | which lines are fenced code | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/docs_links.py:15 | CODE_SPAN | regex | code spans skipped by the link check | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/docs_links.py:17 | HEADING | regex | heading anchors | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/docs_links.py:18 | EXTERNAL | regex | which links are external | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/codenames.py:18 | code_name | string | which tokens count as code names | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/commit.py:38 | message | string | whether a commit message is refused | none: format check of the commit message argument | - | keep |
| agent-pipeline/tools/qrun.py:98 | ANSI | regex | colour codes removed from output | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun.py:122 | _test_env | string | test env of a job worktree | none: folder layout of the worktree | - | keep |
| agent-pipeline/tools/qrun.py:320 | ruff_excerpts | regex | which ruff lines are kept | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun.py:325 | _failure_excerpts | string | which excerpt reader is used | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun.py:390 | _tested_folder | string | which folder the command tests | none: command text parsing, not prose | - | keep |
| agent-pipeline/tools/qrun_parts.py:9 | NODE_KEY | regex | node test count lines | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:10 | CARGO_RES | regex | cargo result lines | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:11 | PYTEST | regex | pytest summary line | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:12 | UNITTEST_RAN | regex | unittest run count line | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:13 | UNITTEST_END | regex | unittest end line | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:14 | UNITTEST_SKIP | regex | unittest skip count | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:16 | FAILWORD | regex | generic failure lines | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:17 | RUFF_FOUND | regex | ruff count line | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:18 | RUFF_KEEP | regex | ruff finding lines | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:80 | _node_failing_blocks | regex | node failing blocks | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:108 | _node_tap_excerpts | regex | node TAP failures | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:137 | _cargo_stdout_blocks | regex | cargo stdout blocks | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:94 | _node_block_keep | string | which lines of a node block are kept | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:127 | node_excerpts | string | where node failures start | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:154 | _cargo_failure_names | string | cargo failed test names | none: tool-output parsing | - | keep |
| agent-pipeline/tools/qrun_parts.py:167 | cargo_excerpts | string | cargo failed result lines | none: tool-output parsing | - | keep |
| agent-pipeline/tools/ptest.py:208 | count_skipped | regex | number of skipped tests in the output | none: tool-output parsing | - | keep |
| agent-pipeline/tools/ptest.py:398 | skips_fail_run | string | whether skips fail the run | none: environment variable value | - | keep |
| agent-pipeline/tools/ui_inventory_check.py:18 | WORD_RE | regex | words of UI labels compared with terms | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/ux_run.py:37 | block | regex | which ux block of the plan is run | none: file format parsing | - | keep |
| agent-pipeline/tools/search/ctx_config.py:55 | pick_roots | regex | which repo roots a text names | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/search/ctx_config.py:68 | pick_root | regex | which repo root a text names | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/search/lsp.py:79 | position | regex | whether a position spec is line:column | none: command text parsing, not prose | - | keep |
| agent-pipeline/tools/search/lsp.py:97 | file_symbols | regex | declarations of a file | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/search/lsp.py:156 | word_at | regex | word under a column | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/search/ask_index.py:413 | _store_chunks | regex | words stored for search | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/search/leads_docs.py:17 | _py_top | regex | first docstring of a file | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/search/leads_docs.py:25 | _script_top | regex | first comment of a script | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/search/leads_docs.py:126 | _refs_in | regex | whether a test names a source file | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/localmodel/agent_files.py:185 | _json_items | regex | JSON items of a model reply | none: parses a model's own reply or call format | - | keep |
| agent-pipeline/tools/localmodel/agent_files.py:270 | note_files | regex | files a brief names, via PATH_RE | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/localmodel/escalation_gate.py:63 | SECURITY_RISK | regex | which ESCALATE lines go to Sonnet without the judge | none: risk-word list for the ESCALATE route without the judge; not a report mark | - | keep |
| agent-pipeline/tools/localmodel/prereview.py:168 | file_mode | regex | which criteria the local review judges | none: reads a named header line | - | keep |
| agent-pipeline/tools/localmodel/prereview.py:69 | verified_fail | string | which cited findings keep a FAIL | none: parses a model's own reply or call format | - | keep |
| agent-pipeline/tools/localmodel/localdev_prompt.py:31 | parse_header | regex | test command and turn settings of a local dev run | none: reads a named header line | - | keep |
| agent-pipeline/tools/localmodel/localdev_prompt.py:48 | command_ok | string | whether a local model command is allowed | none: command guard on the command text | - | keep |
| agent-pipeline/tools/localmodel/localdev_pack.py:52 | ID_RE | regex | identifiers quoted in text | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/localmodel/localdev_pack.py:55 | DEF_RE | regex | which hits are definitions | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/localmodel/localdev_pack.py:31 | cite_check | regex | which cited lines of a model pack exist | none: parses a model's own reply or call format | - | keep |
| agent-pipeline/tools/localmodel/localdev_pack.py:58 | goal_identifiers | regex | identifiers searched for a pack | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/localmodel/plan_context.py:229 | REQUEST_PATH_RE | regex | paths named in a request used as leads | none: navigation or context lookup, changes no route | - | keep |
| agent-pipeline/tools/localmodel/vibe_bakeoff.py:43 | ID_RE | regex | model ids in a reply | none: parses a model's own reply or call format | - | keep |
| agent-pipeline/tools/localmodel/vibe_bakeoff.py:44 | DROPPED_NONE_RE | regex | whether nothing was dropped | none: parses a model's own reply or call format | - | keep |
| agent-pipeline/tools/retro/ab_caveman.py:34 | BLOCK_RE | regex | block removed for the comparison arm | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/ab_caveman.py:106 | strip_block | regex | whether exactly one block exists | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/agent_cost.py:28 | LIMITER_RE | regex | commands that limit output | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/denials.py:19 | ENV_RE | regex | env prefix of a denied command | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/denials.py:61 | family | string | denial family | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/feature_retro.py:31 | ASK_TASK_RE | regex | task prefix of an ask | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/feature_retro.py:32 | ASK_PATH_RE | regex | report file of an ask | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/ledger.py:35 | TASK_RE | regex | task id of a session | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/ledger.py:36 | DONE_RE | regex | done tasks of a task file | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/retro_numbers.py:367 | digest_check | regex | digest total line | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/retro_gate_lines.py:126 | _count_review_round | string | review round outcome | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/retro_gate_lines.py:171 | _gate_rows | string | gate veto rows | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/stale_findings.py:19 | CITE_RE | regex | cited lines of a finding | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro/stale_findings.py:20 | HUNK_RE | regex | changed line ranges of a diff | none: retro analysis, changes no route | - | keep |
| agent-pipeline/tools/retro_lessons_check.py:16 | HEAD_RE | regex | sections of the lessons file | none: file format parsing | - | keep |

Scanned: agent-pipeline/tools/cmd_guard.py, agent-pipeline/tools/cmd_guard_rules.py, agent-pipeline/tools/codenames.py, agent-pipeline/tools/docs_links.py, agent-pipeline/tools/model_guard.py, agent-pipeline/tools/no_pipeline_literals.py, agent-pipeline/tools/ops_steps.py, agent-pipeline/tools/plan_later_clear.py, agent-pipeline/tools/ptest_db.py, agent-pipeline/tools/ptest.py, agent-pipeline/tools/qrun_parts.py, agent-pipeline/tools/qrun.py, agent-pipeline/tools/research_apply.py, agent-pipeline/tools/retro_lessons_check.py, agent-pipeline/tools/review_guard.py, agent-pipeline/tools/review_guard_rules.py, agent-pipeline/tools/ruff_baseline.py, agent-pipeline/tools/servectl.py, agent-pipeline/tools/sync_caveman.py, agent-pipeline/tools/testrun.py, agent-pipeline/tools/ui_inventory_check.py, agent-pipeline/tools/ux_run.py, agent-pipeline/tools/wt.py
Scanned: agent-pipeline/tools/audit/audit_enrich.py, agent-pipeline/tools/audit/audit_parsers.py, agent-pipeline/tools/audit/audit_run.py, agent-pipeline/tools/audit/final_check.py, agent-pipeline/tools/audit/gate_tail.py, agent-pipeline/tools/audit/gatewatch.py, agent-pipeline/tools/audit/qualityrun.py, agent-pipeline/tools/audit/swallow_scan.py, agent-pipeline/tools/audit/taskgates.py
Scanned: agent-pipeline/tools/localmodel/agent_files.py, agent-pipeline/tools/localmodel/agent_files_rules.py, agent-pipeline/tools/localmodel/askmodel.py, agent-pipeline/tools/localmodel/check_bakeoff_result.py, agent-pipeline/tools/localmodel/escalation_gate.py, agent-pipeline/tools/localmodel/find_eval.py, agent-pipeline/tools/localmodel/localdev_pack.py, agent-pipeline/tools/localmodel/localdev_prompt.py, agent-pipeline/tools/localmodel/localdev.py, agent-pipeline/tools/localmodel/plan_context_parts.py, agent-pipeline/tools/localmodel/plan_context.py, agent-pipeline/tools/localmodel/prereview.py, agent-pipeline/tools/localmodel/related_files.py, agent-pipeline/tools/localmodel/safeshell.py, agent-pipeline/tools/localmodel/vibe_bakeoff.py
Scanned: agent-pipeline/tools/retro/ab_caveman.py, agent-pipeline/tools/retro/agent_cost.py, agent-pipeline/tools/retro/block_causes.py, agent-pipeline/tools/retro/denials.py, agent-pipeline/tools/retro/feature_retro.py, agent-pipeline/tools/retro/incidents.py, agent-pipeline/tools/retro/lead_cost.py, agent-pipeline/tools/retro/ledger.py, agent-pipeline/tools/retro/retro_gate_lines.py, agent-pipeline/tools/retro/retro_numbers.py, agent-pipeline/tools/retro/session_scan.py, agent-pipeline/tools/retro/stale_findings.py
Scanned: agent-pipeline/tools/search/ask_code.py, agent-pipeline/tools/search/ask_index.py, agent-pipeline/tools/search/ctx_config.py, agent-pipeline/tools/search/leadparts.py, agent-pipeline/tools/search/leads_docs.py, agent-pipeline/tools/search/local.py, agent-pipeline/tools/search/lsp_client.py, agent-pipeline/tools/search/lsp.py, agent-pipeline/tools/search/strata.py
Scanned: agent-pipeline/tools/commit.py, agent-pipeline/tools/testrun.py
