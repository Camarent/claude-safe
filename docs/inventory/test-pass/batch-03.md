# Batch 03 fragment

Verdicts per file of batch 03. Mutations are named in the reason column of the rows they test.

| path | verdict | reason | tests-checked |
| --- | --- | --- | --- |
| agent-pipeline/tools/tests/test_cmd_guard_msgs.py | keep | deny messages name the fix form the agent must run | 9 read |
| agent-pipeline/tools/tests/test_cmd_guard_parse.py | keep | timeout and sh -c parsing checked through verdict() | 5 read |
| agent-pipeline/tools/tests/test_cmd_guard_sed.py | keep | print-only sed allowed, edit and write forms denied | 5 read |
| agent-pipeline/tools/tests/test_cmd_guard_tailpipe.py | keep | pipe into head, tail or wc allowed; decoys stay denied | 2 read |
| agent-pipeline/tools/tests/test_cmdindex.py | keep | wrapper index, sync and check behaviours, SEARCH_TOOL_NAMES tied to the lp alias (real, kept) | 15 read; mutation: SEARCH_TOOL_NAMES alias lp->qrun, RED (test_search_tool_names_come_from_index) |
| agent-pipeline/tools/tests/test_cmdindex_safety.py | keep | stale cleanup keeps hand-made files and removes generated ones | 5 read |
| agent-pipeline/tools/tests/test_codesrv_nav.py | keep | nav served from pool, fallback, pool close, signal exit; test_no_kind_still_runs_find is mock-only, kept as the no-fallback pin | 11 read; mutation: FILES drops lsp_pool.py, RED (test_files_and_limits); mutation: codesrv ask_code.main call result forced to 3, RED (test_no_kind_still_runs_find) |
| agent-pipeline/tools/tests/test_codesrv_paths.py | keep | request handling over a socketpair (out/err/code, exit codes, restart on version mismatch, garbage swallowed), server socket privacy and idle exit; test_ok (normal out/err/code) and test_router (flush, write fallthrough, thread buffer) read and kept, real; test_version_helper pins version() to the max mtime | 12 read; mutation: version() max->min, RED (test_version_helper) |
| agent-pipeline/tools/tests/test_commit.py | keep | subject rules and trailer from config; the strict subject check and trailer tests read | 5 read |
| agent-pipeline/tools/tests/test_common_args.py | keep | add_common_args defaults and required flags, four cases | 4 read |
| agent-pipeline/tools/tests/test_community_files.py | keep | named criteria c1 to c3 for community files and release headings; c3 cases are mutation tests of the changelog check | 6 read |
| agent-pipeline/tools/tests/test_configuration.py | keep | defaults, overrides, cache, git branch lookup, repo key and template; clear_cache test checks the private cache dict, kept as the only observable pin of clear_cache | 13 read; mutation: clear_cache no-op, RED (test_clear_cache_forgets_results) |
| agent-pipeline/tools/tests/test_configuration_each.py | keep | each-entry validation names index and field | 10 read |
| agent-pipeline/tools/tests/test_configuration_facade.py | change | facade key names and defaults; test_default_flags_hold_bash_entries was weak (mutation dropping BASH_ALLOW from the flag string passed it), now test_default_flags_hold_every_bash_allow_entry; the mutation fails it | 4 read |
| agent-pipeline/tools/tests/test_configuration_facade_guard.py | keep | submodule listing and no conflicting names | 4 read |
| agent-pipeline/tools/tests/test_configuration_lazy.py | keep | lazy import and patch restore | 7 read |
| agent-pipeline/tools/tests/test_configuration_openapi_pin.py | keep | openapi pin value: valid, stripped, off, malformed | 4 read |
| agent-pipeline/tools/tests/test_configuration_settings_p4.py | keep | settings precedence, env overrides, per-run overlays and broken-file errors, real; test_gitignore_lists_the_local_file pins a text line, kept with mutation | 17 read; mutation: .gitignore local-file line changed, RED (test_gitignore_lists_the_local_file) |
| agent-pipeline/tools/tests/test_constants_sweep.py | keep | guard fails with a hit list when a literal reappears in a tool file | 1 read |
| agent-pipeline/tools/tests/test_consumer_files.py | keep | tracked-file guard for synced items | 6 read |
| agent-pipeline/tools/tests/test_context_eval.py | change | recall, overlap and spread; test_spread renamed to test_spread_is_min_and_max_and_zero_for_empty (name was vague); mutation of spread (min to max) made it fail | 4 read |
| agent-pipeline/tools/tests/test_coverage_env.py | keep | COVERAGE_FILE per command and ptest cov pin; mocks only the subprocess boundary | 2 read |
| agent-pipeline/tools/tests/test_decisions_doc.py | keep | Problem 1 to 13 need a reason; test_readme_mentions_notes is a text pin, kept as the README contract | 3 read; mutation: README retry line needle changed, RED (test_readme_mentions_notes) |
| agent-pipeline/tools/tests/test_default_dir.py | keep | nested repo resolves to workspace; cwd fallback; mutation of the fallback return made the fallback test fail | 2 read |
| agent-pipeline/tools/tests/test_denial_log.py | keep | log line fields, env names and 200-char cut | 8 read |
| agent-pipeline/tools/tests/test_denials.py | keep | denial family labels, transcript scan, fix lines, denial rows per guard and session; all drive real code, none weak | 11 read; no mutation (no weak test) |
| agent-pipeline/tools/tests/test_depends.py | keep | depends parse and validation, hold of dependents, wave order, stub plan, flag events, overview counts; all drive real code, none weak | 12 read; no mutation (no weak test) |
| agent-pipeline/tools/tests/test_deps_sweep.py | keep | sweep merge and hold states, fast-forward, opt-outs, no-checks token, CI read from workflow runs; test_pr_checks_plain_green_via_runs deleted as a duplicate of test_pr_checks_green_via_runs (both returncode 0, the second is covered by the red/none/unrelated-error tests) | 11 read after merge (12 before); mutation: none (merge only) |
| agent-pipeline/tools/tests/test_dev_cwd_notes.py | keep | write and rework notes name the current directory; mutation of the wording made the write-note test fail | 2 read |
| agent-pipeline/tools/tests/test_dev_gate_audit.py | keep | gate audit warnings (full gate, repeat, slow call, per-task metrics), never-raise on broken config; all real | 14 read; no mutation (no weak test) |
| agent-pipeline/tools/tests/test_dev_gate_brief.py | keep | dev brief names full-gate commands, format line and timeout rule from the setting; checks the rule phrases the brief needs; all real | 7 read; no mutation (no weak test) |
| agent-pipeline/tools/tests/test_dev_scope_brief.py | keep | dev prompt says predicted paths are a hint; mutation of DEV_SCOPE_NOTE wording ("hint" to "note") made both dev-prompt tests fail | 3 read |
| agent-pipeline/tools/tests/test_dev_sh_ccn.py | keep | real ccn run: limit 15 passes CCN 13, limit 12 fails | 2 read |
| agent-pipeline/tools/tests/test_dev_sh_sync.py | keep | sync and lockcheck exit codes; sync and lockcheck exit codes, pr-ready lock note never blocks; real shell runs; real uv dir case overlaps test_dev_sync_guard, both kept | 9 read; no mutation (no weak test) |
| agent-pipeline/tools/tests/test_dev_sync_guard.py | keep | real uv dir syncs with fake uv on PATH and no guard message; overlaps test_dev_sh_sync | 1 read |
| agent-pipeline/tools/tests/test_dev_tools.py | keep | tool wrapper refuses unknown tools, appends given paths, runs the fake tool; all drive real code | 7 read; no mutation (no weak test) |
| agent-pipeline/tools/tests/test_dispatch_task.py | keep | task from log, task key wins, unknown dispatch gives None; mutation of dispatch_task (task key dropped) made test_task_key_wins fail | 3 read |
| agent-pipeline/tools/tests/test_docfix_step.py | keep | doc fix pair parse, apply once, script commit, dispatch glue, auditor retry; all real | 11 read; no mutation (no weak test) |
| agent-pipeline/tools/tests/test_docs_links.py | keep | broken file and anchor detection, fenced blocks and inline code skipped, exit codes; test_backticked_names_are_not_checked is a negative substring check, kept (mutation catches it) | 8 read; mutation: problems reads raw lines, RED (test_backticked_names_are_not_checked) |
