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
none

## 06-report-marks
none
