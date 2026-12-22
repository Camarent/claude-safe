# Plan lint: plan_check, cli_plan and brieflint decisions

Regex, string and order decisions of the plan check modules (`plan_check*`, not `plan_check_publish`), the `cli_plan*` commands and `brieflint`. Open rows read prose for a fact the planner knows (phase `04-task-covers`); keep rows are lint of prose as prose, parsing of a tool's own output or config, or structure of the plan tree.

| path:line | symbol | kind | decides | field | phase | status |
|---|---|---|---|---|---|---|
| agent-pipeline/tools/pipeline/plan_check_task.py:121 | SYMBOL_RE | regex | which backticked names in Goal and Done must exist in the repo | Goal and Done prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_task.py:130 | _unplanned_test_files | string | which test files a task names in its text but does not predict | task text | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_task.py:141 | DEFINED_NAME_RE | regex | which names a repo source file defines | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_task.py:178 | check_test_globs | string | whether a Test line glob token matches a repo file | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_task.py:213 | _exists_hit | regex | parses the path and line of a git grep result | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_task.py:266 | _field_cites | regex | which path cites Goal, Done and Pattern name | Goal, Done and Pattern prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_task.py:276 | _in_tree_msg | regex | which symbol a Done cite names before it | Done prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_task.py:326 | _marked | string | whether the lead-verified word sits outside a code span (code spans stripped by _CODE_SPAN) | Done and Test prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_task.py:341 | check_test_quoting | regex | quoting of the grep argument on a Test line | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_task.py:370 | check_denied_commands | string | whether a Test command starts with a denied command | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_task.py:385 | WARN_COUNT_RE | regex | how many warnings the Goal says the task makes | Goal prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_task.py:402 | _repo_prefixed | string | a repo prefix before a path in Predicted, Pattern or Test (the field lines come from PATH_FIELD_RE in check_repo_prefix) | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_task.py:429 | check_work_paths | regex | a relative .work path in Predicted or Done (the field lines come from WORK_OUTPUT_RE, the path from RELATIVE_WORK_RE) | none: lint of prose as prose, the text form only, no planner fact | - | keep |
| agent-pipeline/tools/pipeline/plan_check_task.py:440 | _suffix_matches | string | a git ls-files path ends with a short name | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_task.py:460 | check_refs | regex | cite form of path:line in task text (its pattern is ANCHOR_RE) | none: lint of prose as prose, the text form only, no planner fact | - | keep |
| agent-pipeline/tools/pipeline/plan_check_task_rules.py:63 | _cli_pin_warning | regex | a --flag the task adds must be pinned by a test | Goal prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_task_rules.py:21 | _test_files | regex | which repo file names are test files | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_task_rules.py:31 | _runs_test | string | whether Test line tokens run a test file | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_task_rules.py:85 | _created_names | regex | names a task says it adds or creates | Goal and Done prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_feature.py:30 | GATE_RE | regex | a phase is gated by its Goal gate line | Goal prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_feature.py:69 | _done_when_files | regex | an ops id named in task text | task text | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_feature.py:80 | BUMP_PHASE | regex | a phase is a version bump phase | phase folder and Goal prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_feature.py:115 | _done_when_shape_problems | regex | done_when starts with a cd into the repo | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_feature.py:133 | _phase_link_problems | order | a phase depends only on an earlier phase | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_network.py:11 | TRIGGER_RE | regex | Done or Test names a registry or docs-site fetch | Done and Test prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_notes.py:43 | _carried_problems | string | a notes bullet starts with a heading or bullet marker | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_notes.py:67 | _carried_ok | regex | a carried note names a task id present in the plan | note bullet prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_notes.py:88 | _notes_naming_paths | regex | a later note names a plan path | none: lint of prose as prose, the text form only, no planner fact | - | keep |
| agent-pipeline/tools/pipeline/plan_check_ops_record.py:11 | OPS_RECORD_RE | regex | a task is an ops record | title and Goal prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_ops_record.py:19 | check_ops_record | string | every Predicted path is under the ops docs prefix and tracked | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_scope.py:11 | _matches | regex | Goal, title or Done text matches a cleanup or test-scope word | title, Goal and Done prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_doc_links.py:16 | _removed | regex | which doc paths a Goal or Done line says are removed or renamed | Goal and Done prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_doc_links.py:28 | _docs | string | repo markdown files by the .md suffix | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_doc_links.py:40 | _links | regex | a doc text links a path | none: lint of prose as prose, the text form only, no planner fact | - | keep |
| agent-pipeline/tools/pipeline/plan_check_test_lines.py:23 | _grep_pattern | string | fixed-strings flag of a grep on a Test line | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_test_lines.py:44 | _test_line_errors | regex | a bracket class in a grep pattern of a Test line | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_test_lines.py:63 | _is_relative_work_path | string | a Test line word starts with .work/ | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/plan_check_test_lines.py:90 | _done_paths | string | Done words that look like a path | Done prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check_test_lines.py:106 | _done_path_error | string | a Done path word equals a Predicted path or basename | Done prose and Predicted paths | 04-task-covers | open |
| agent-pipeline/tools/pipeline/plan_check.py:250 | errors_of | string | a problem line has the error level | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/cli_plan.py:226 | _known_deps | string | a dependency id starts with task- | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/cli_plan_batch.py:13 | _batch_args | string | a batch item uses a forbidden key | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/cli_plan_batch.py:105 | _add_depends | string | a dependency id starts with task- | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/cli_plan_batch.py:119 | _depends_report | string | which lint lines belong to moved tasks, by prefix | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/cli_plan_batch.py:134 | _apply_fields | string | a batch field name routes to paths, test or title | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/cli_plan_check.py:15 | report_check | order | findings print errors first | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/pipeline/cli_plan_check.py:15 | report_check | string | counts findings with the error mark for the exit code | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:26 | OWNER_CITE_RE | regex | a line names an owner label A1-A5 or the word owner in prose | none: lint of prose as prose, the text form only, no planner fact | - | keep |
| agent-pipeline/tools/brieflint.py:27 | JQ_RE | regex | a jq command reads a json file in a Test line | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:32 | CHAIN_OPS_RE | regex | a Test line uses a shell operator | none: the tool's own format or config, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:28 | JQ_CHAIN_RE | regex | the leading dotted key chain of a jq filter in a Test line | none: the tool's own Test-line format, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:29 | JQ_KEY_RE | regex | whether a chain key is a plain name the walk can check | none: the tool's own Test-line format, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:30 | JQ_STRING_RE | regex | quoted strings dropped from a jq filter before the key walk | none: the tool's own Test-line format, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:31 | QRUN_HEAD_RE | regex | a call opens with cs-qrun and its `--` | none: the tool's own Test-line format, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:33 | READ_ONLY_TAIL_RE | regex | a redirect or substitution makes a chain segment not read-only | none: the tool's own Test-line format, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:36 | _missing_jq_key | string | a filter with a pipe is skipped; else the first key of the chain the data lacks | none: the tool's own Test-line format, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:70 | _test_line_problems | regex | a Test line uses grep -c without a negated grep | none: the tool's own Test-line format, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:85 | _chain_problems | order | the first && segment is cs-qrun, later segments are cs-qrun or read-only | none: the tool's own Test-line format, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:101 | _test_prefix_problems | regex | a Test line has a VAR= prefix, env, cd or an unquoted glob, quoted text stripped first | none: the tool's own Test-line format, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:115 | _runner_problems | regex | the qrun test command is present, the owner header and no tail or head pipe in the brief | none: the brief header and Test-line format, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:115 | _runner_problems | regex | an ASR or harvest word in the brief prose needs a Device line | brief prose: ASR and harvest words | 04-task-covers | open |
| agent-pipeline/tools/brieflint.py:128 | _anchor_problem | regex | the Pattern line names path:line or is flagged | none: lint of the Pattern line text form only, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:138 | _brief_problems | regex | the brief has a Predicted paths line and a Done line | brief prose: Predicted paths and Done lines | 04-task-covers | open |
| agent-pipeline/tools/brieflint.py:138 | _brief_problems | regex | an absolute cd in a command, and the path:line cite form; the OWNER_CITE_RE row covers its use here | none: lint of prose and command text as text, no planner fact read from prose | - | keep |
| agent-pipeline/tools/brieflint.py:156 | _research_rows_problems | regex | a research brief whose Done says one row per X has a turns cap over the research cap | brief prose: Type, Done and turns lines | 04-task-covers | open |
| agent-pipeline/tools/brieflint.py:168 | lint | regex | the brief states a turn budget | brief prose: turns line | 04-task-covers | open |

Scanned: agent-pipeline/tools/pipeline/plan_check.py, agent-pipeline/tools/pipeline/plan_check_doc_links.py, agent-pipeline/tools/pipeline/plan_check_feature.py, agent-pipeline/tools/pipeline/plan_check_network.py, agent-pipeline/tools/pipeline/plan_check_notes.py, agent-pipeline/tools/pipeline/plan_check_ops_record.py, agent-pipeline/tools/pipeline/plan_check_scope.py, agent-pipeline/tools/pipeline/plan_check_stage.py, agent-pipeline/tools/pipeline/plan_check_task.py, agent-pipeline/tools/pipeline/plan_check_task_rules.py, agent-pipeline/tools/pipeline/plan_check_test_lines.py, agent-pipeline/tools/pipeline/cli_plan.py, agent-pipeline/tools/pipeline/cli_plan_batch.py, agent-pipeline/tools/pipeline/cli_plan_check.py, agent-pipeline/tools/brieflint.py
