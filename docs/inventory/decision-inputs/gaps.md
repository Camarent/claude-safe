# Gap list

## 02-event-cause
- agent-pipeline/tools/pipeline/claude.py limit_wait: add claude to 02-event-cause
- agent-pipeline/tools/pipeline/driver.py _run_script: add driver to 02-event-cause
- agent-pipeline/tools/pipeline/driver.py _auditor_turns: add driver to 02-event-cause
- agent-pipeline/tools/pipeline/driver.py output_env: add driver to 02-event-cause
- agent-pipeline/tools/pipeline/driver.py session_end_reason: add driver to 02-event-cause
- agent-pipeline/tools/pipeline/driver_probe.py other_driver: add driver_probe to 02-event-cause
- agent-pipeline/tools/pipeline/driver_reexec.py _under_tools: add driver_reexec to 02-event-cause
- agent-pipeline/tools/pipeline/provider_vibe.py _journal: add provider_vibe to 02-event-cause
- agent-pipeline/tools/pipeline/provider_vibe.py _with_journal: add provider_vibe to 02-event-cause
- agent-pipeline/tools/pipeline/provider_vibe.py _is_transient: add provider_vibe to 02-event-cause
- agent-pipeline/tools/pipeline/provider_vibe.py failure_kind: add provider_vibe to 02-event-cause
- agent-pipeline/tools/pipeline/provider_vibe.py _early_result: add provider_vibe to 02-event-cause
- agent-pipeline/tools/pipeline/cli_retry.py _next_retry_id: add cli_retry to 02-event-cause
- agent-pipeline/tools/pipeline/verify_retry.py verify_step: add verify_retry to 02-event-cause
- agent-pipeline/tools/pipeline/classify.py env_failure: add classify to 02-event-cause
- agent-pipeline/tools/pipeline/classify.py classify_test_run: add classify to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_guard.py _is_report: add vibe_guard to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_guard.py _allowed: add vibe_guard to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_guard.py _claude_folder: add vibe_guard to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine.py _operand_inside: add vibe_confine to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine.py _grep_tree_inside: add vibe_confine to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine.py _ls_recursive: add vibe_confine to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine.py _ls_paths: add vibe_confine to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine.py _find_paths: add vibe_confine to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine.py _follows_links: add vibe_confine to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine.py _cd_dir: add vibe_confine to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine.py _segment_cwds: add vibe_confine to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine.py _cd_target: add vibe_confine to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine.py _brace_read_reason: add vibe_confine to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine.py _redirect_reason: add vibe_confine to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine.py _write_reason: add vibe_confine to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine_rules.py _without_redirect_words: add vibe_confine_rules to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine_rules.py _plain_redirects: add vibe_confine_rules to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine_rules.py _relative_redirect_reason: add vibe_confine_rules to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine_rules.py _writes_in_place: add vibe_confine_rules to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine_rules.py _first_relative_operand: add vibe_confine_rules to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine_rules.py _runner_reason: add vibe_confine_rules to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine_rules.py _under: add vibe_confine_rules to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine_rules.py _grep_parts: add vibe_confine_rules to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine_rules.py _without_recursion: add vibe_confine_rules to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine_rules.py _all_files: add vibe_confine_rules to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_confine_rules.py _cd_to_cwd: add vibe_confine_rules to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_git.py split_with_separators: add vibe_git to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_git.py argv_of: add vibe_git to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_git.py argv_of: add vibe_git to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_git.py shell_c_body: add vibe_git to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_git.py _git_sub_index: add vibe_git to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_git.py _config_positionals: add vibe_git to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_git.py _config_alias_write: add vibe_git to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_git.py env_config_reason: add vibe_git to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_git.py _git_config_names: add vibe_git to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_git.py git_reason: add vibe_git to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_outputs.py spelled_refusal: add vibe_outputs to 02-event-cause
- agent-pipeline/tools/pipeline/vibe_outputs.py protected_output: add vibe_outputs to 02-event-cause
- agent-pipeline/tools/pipeline/cli_wave_ask.py _is_detail: add cli_wave_ask to 02-event-cause
- agent-pipeline/tools/pipeline/cli_wave_ask.py _ask_groups: add cli_wave_ask to 02-event-cause
- agent-pipeline/tools/pipeline/cli_wave_ask.py _ask_text: add cli_wave_ask to 02-event-cause
- agent-pipeline/tools/pipeline/cli_wave_status.py _MERGE_STEP: add cli_wave_status to 02-event-cause
- agent-pipeline/tools/pipeline/steps_phase.py _only_docs_since: add steps_phase to 02-event-cause
- agent-pipeline/tools/pipeline/requests.py _invalid_reason: add requests to 02-event-cause
- agent-pipeline/tools/pipeline/requests.py _invalid_reason: add requests to 02-event-cause
- agent-pipeline/tools/pipeline/util.py work_subdir: add util to 02-event-cause
- agent-pipeline/tools/pipeline/util.py strip_qrun_prefix: add util to 02-event-cause
- agent-pipeline/tools/pipeline/qrun_chain.py SUBSTITUTION: add qrun_chain to 02-event-cause
- agent-pipeline/tools/pipeline/qrun_chain.py REDIRECT: add qrun_chain to 02-event-cause
- agent-pipeline/tools/pipeline/qrun_chain.py strip_prefix: add qrun_chain to 02-event-cause
- agent-pipeline/tools/pipeline/qrun_chain.py QRUN_HEAD: add qrun_chain to 02-event-cause
- agent-pipeline/tools/pipeline/affected.py importers: add affected to 02-event-cause
- agent-pipeline/tools/pipeline/affected.py runs_ptest: add affected to 02-event-cause
- agent-pipeline/tools/pipeline/audit_sec.py _is_test_path: add audit_sec to 02-event-cause
- agent-pipeline/tools/pipeline/audit_sec.py _risky_hunk_line: add audit_sec to 02-event-cause
- agent-pipeline/tools/pipeline/audit_web_phases.py _has_ux_block: add audit_web_phases to 02-event-cause
- agent-pipeline/tools/pipeline/dev_gate_audit.py _full_cmd_of: add dev_gate_audit to 02-event-cause
- agent-pipeline/tools/pipeline/extra_tools.py rows: add extra_tools to 02-event-cause
- agent-pipeline/tools/pipeline/generated.py is_generated: add generated to 02-event-cause
- agent-pipeline/tools/pipeline/fixer_hook.py stage_of: add fixer_hook to 02-event-cause
- agent-pipeline/tools/pipeline/stagedir.py stage_root: add stagedir to 02-event-cause
- agent-pipeline/tools/pipeline/stage_recall.py covered: add stage_recall to 02-event-cause
- agent-pipeline/tools/pipeline/shellwords.py short_flag: add shellwords to 02-event-cause

## 03-fix-origin
none

## 04-task-covers
none

## 05-event-links
- agent-pipeline/tools/pipeline/graph_merge_steps.py _tried: add graph_merge_steps to 05-event-links
- agent-pipeline/tools/pipeline/graph_merge_steps.py _late_batch: add graph_merge_steps to 05-event-links
- agent-pipeline/tools/pipeline/steps_env.py env_repair_kind: add steps_env to 05-event-links
- agent-pipeline/tools/pipeline/graph_merge_steps.py _late_batches: add graph_merge_steps to 05-event-links

## 06-report-marks
- agent-pipeline/tools/pipeline/steps_finaltest.py test_files: add steps_finaltest to 06-report-marks
- agent-pipeline/tools/pipeline/steps_verify.py blocked_for_checks: add steps_verify to 06-report-marks
- agent-pipeline/tools/pipeline/steps_docfix.py DOCFIX_LINE: add steps_docfix to 06-report-marks
- agent-pipeline/tools/pipeline/webtest_report.py SHA_RE: add webtest_report to 06-report-marks
- agent-pipeline/tools/pipeline/report_preflight.py MUTATION_NAMED: add report_preflight to 06-report-marks
- agent-pipeline/tools/pipeline/report_preflight.py VERIFY_DONE_LINE: add report_preflight to 06-report-marks
- agent-pipeline/tools/pipeline/report_preflight.py CANDIDATE_WORD: add report_preflight to 06-report-marks
- agent-pipeline/tools/pipeline/fixer_report.py parse_header: add fixer_report to 06-report-marks
- agent-pipeline/tools/pipeline/audit_format.py _header_sha: add audit_format to 06-report-marks
- agent-pipeline/tools/pipeline/acceptance.py _MANUAL_VERDICT_RE: add acceptance to 06-report-marks
- agent-pipeline/tools/pipeline/claude.py report_done: add claude to 06-report-marks
- agent-pipeline/tools/pipeline/driver.py _report_text: add driver to 06-report-marks
- agent-pipeline/tools/pipeline/routed_session.py _escalate_report: add routed_session to 06-report-marks
- agent-pipeline/tools/pipeline/vibe_guard.py report_verdict_ok: add vibe_guard to 06-report-marks
- agent-pipeline/tools/pipeline/cli_wave_ask.py _ask_tail: add cli_wave_ask to 06-report-marks
- agent-pipeline/tools/pipeline/steps_fields.py escalate_reason: add steps_fields to 06-report-marks
- agent-pipeline/tools/pipeline/remit_split.py out_of_remit_split: add remit_split to 06-report-marks
- agent-pipeline/tools/pipeline/remit_split.py roadmap_split: add remit_split to 06-report-marks
- agent-pipeline/tools/pipeline/remit_split.py older_split: add remit_split to 06-report-marks
- agent-pipeline/tools/localmodel/escalation_gate.py security_escalation: add escalation_gate to 06-report-marks
- agent-pipeline/tools/ops_steps.py KEEP_REPORT_RE: add ops_steps to 06-report-marks
- agent-pipeline/tools/research_apply.py VERDICT_PREFIX: add research_apply to 06-report-marks
- agent-pipeline/tools/audit/taskgates.py _stamp_green: add taskgates to 06-report-marks
- agent-pipeline/tools/audit/taskgates.py run: add taskgates to 06-report-marks
- agent-pipeline/tools/localmodel/escalation_gate.py SECURITY_RISK: add escalation_gate to 06-report-marks
