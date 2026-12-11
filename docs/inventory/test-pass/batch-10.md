# batch 10

| path | verdict | reason | tests-checked |
| --- | --- | --- | --- |
| agent-pipeline/tools/tests/test_plan_publish_line.py | change | split PublishLine base so RequestCopyAndAppend no longer re-runs 6 inherited tests | 12 passed |
| agent-pipeline/tools/tests/test_plan_quotes.py | keep | asserts the named behaviour, setup minimal | all read; no weak test |
| agent-pipeline/tools/tests/test_plan_regex_clause.py | keep | asserts the named behaviour, setup minimal | all read; no weak test |
| agent-pipeline/tools/tests/test_plan_research.py | keep | asserts the named behaviour, setup minimal | all read; no weak test |
| agent-pipeline/tools/tests/test_plan_research_hint.py | keep | asserts the named behaviour, setup minimal | all read; no weak test |
| agent-pipeline/tools/tests/test_plan_research_web.py | keep | asserts the named behaviour, setup minimal | all read; no weak test |
| agent-pipeline/tools/tests/test_plan_review.py | keep | prompt text pinned with the rule | mutation: prompt "must name every" -> "may name any": red, reverted |
| agent-pipeline/tools/tests/test_plan_review_feature.py | keep | asserts the named behaviour, setup minimal | all read; no weak test |
| agent-pipeline/tools/tests/test_plan_review_rerun.py | keep | asserts the named behaviour, setup minimal | all read; no weak test |
| agent-pipeline/tools/tests/test_plan_review_run.py | keep | asserts the named behaviour, setup minimal | all read; no weak test |
| agent-pipeline/tools/tests/test_plan_review_settings.py | keep | asserts the named behaviour, setup minimal | all read; no weak test |
| agent-pipeline/tools/tests/test_plan_reviewer_rules.py | keep | rule text pinned with the rule | mutation: plan-reviewer.md "uncited symbol" -> "cited symbol": red, reverted |
| agent-pipeline/tools/tests/test_plan_row_sharing.py | keep | 8 tests: rows-vs-mass overlap table (6 subTests), helper paths, shared/registry/size warning levels and Affected-tests brief text on synthetic tasks | all 8 read; tempdir+addCleanup; no weak test |
| agent-pipeline/tools/tests/test_plan_rules.py | change | 34 tests pin size caps, gate mentions, untracked/nested-repo git checks, done_when, acceptance globs, release flag, generated delete, skip-gate; moved misplaced __main__ block to file end so it runs every class | all 34 read; TemporaryDirectory per test; weak: test_oversized_task_keeps_haiku pins a constant, mutation tasks.py bullet row owner_sonnet False->True: red, reverted |
| agent-pipeline/tools/tests/test_plan_run_brief.py | keep | marker plus constant mutation test already inside | all read; mutation test in file |
| agent-pipeline/tools/tests/test_plan_run_gaps_final.py | keep | 4 tests assert rc and exact GAPS.md / PLAN_REVIEW_GAPS_FILE state after a clean or failing final plan-review pass, sessions mocked | all 4 read; tracked_mkdtemp+addCleanup; no weak test |
| agent-pipeline/tools/tests/test_plan_run_steps.py | keep | 2 tests assert plan-step start/done pairs per step, plan-fix pair and the 'plan-fix rounds' count in the OK line | all 2 read; fake claude session, real plan_run, tracked_mkdtemp; no weak test |
| agent-pipeline/tools/tests/test_plan_shared_waves.py | keep | 5 tests assert the exact shared: warning text per wave layout, none across waves | all 5 read; tempdir+addCleanup; no weak test |
| agent-pipeline/tools/tests/test_plan_steps.py | keep | exact line equality on synthetic events; TemporaryDirectory | all read; no weak test |
| agent-pipeline/tools/tests/test_plan_task_cap.py | keep | 4 tests run cli_plan: cap refusal rc 2 writes nothing and says to merge tasks, below cap writes, batch past cap adds none | all 4 read; tracked_mkdtemp; no weak test |
| agent-pipeline/tools/tests/test_plan_task_headers.py | keep | 9 tests assert Type/Outputs/Inputs headers rendered, written by task and batch, TASKS row type, absent flags write none, unknown type rejected, research consumer check | all 9 read; git temp repo via isolate_cwd+tracked_mkdtemp; no weak test |
| agent-pipeline/tools/tests/test_plan_testcmd.py | change | 19 tests assert bare-pytest, testban, qrun-op and test-comment errors and levels; renamed test_python_dash_m_pytest_warns to _is_one_problem (it is an error-level problem, name was false) | all 19 read; TemporaryDirectory, injected probe; no weak test |
| agent-pipeline/tools/tests/test_plan_testcmd_chain.py | keep | 16 tests assert chain errors name the offending part; qrun, read-only, env-prefix and quoted chains pass | all 16 read; TemporaryDirectory; no weak test |
| agent-pipeline/tools/tests/test_plan_testcmd_gate_usage.py | keep | 18 tests assert gate_usage path/tier/path_flags rules and ConfigError on malformed config | all 18 read; mocked project config, TemporaryDirectory; no weak test |
| agent-pipeline/tools/tests/test_plan_testcmd_probe.py | keep | 9 tests assert the probe picks the testrunner error reason, is not run for non-pytest lines, and is cached (called once) | all 9 read; mocked subprocess, cache_clear in addCleanup; no weak test |
| agent-pipeline/tools/tests/test_plan_testline_rules.py | keep | 12 tests: C1-C4 each have a failing case, a decoy that must pass and wiring into task_file_problems | all 12 read; TemporaryDirectory; no weak test |
| agent-pipeline/tools/tests/test_plan_testrun.py | keep | judge table (12 subTests, rejected rows must name the task) plus 3 testrun_stage tests on a real git repo: reject no-match, skip webtest/report, worktree removed | all 4 read; fake runner; mutation plan_testrun worktree remove->list: test_cleans_up_worktree red, reverted |
| agent-pipeline/tools/tests/test_plan_ui_e2e.py | keep | 8 tests assert the e2e: error fires only for a ui stage without a real-server e2e Done; decoys and audit-fix pass or fail as named; check_stage reaches it | all 8 read; tracked_mkdtemp; no weak test |
| agent-pipeline/tools/tests/test_plan_ui_flag.py | keep | 5 tests run cli_plan: ui path sets flag and UI: yes once, decoy leaves it off, no-ui opt-out kept | all 5 read; git temp repo, isolate_cwd, tracked_mkdtemp; no weak test |
| agent-pipeline/tools/tests/test_plan_ui_flag_check.py | keep | 10 tests assert UI: line vs Predicted paths and title agreement, GUI: decoy passes, check_stage reaches it | all 10 read; tracked_mkdtemp; no weak test |
| agent-pipeline/tools/tests/test_plan_webtest_paths.py | keep | asserts exact outputs, addCleanup tempdir | all read; no weak test |
| agent-pipeline/tools/tests/test_plan_wiring.py | keep | 9 tests assert wiring:/reach: problems and their error/warn levels on a temp git repo; no setting means no check | all 9 read; tempdir+addCleanup; no weak test |
| agent-pipeline/tools/tests/test_plan_wiring_orphans.py | keep | 14 tests assert orphan listing on real two-commit git repos (comment/string decoy, alias, relative, non-ASCII, knip entries) and main() output file and exit 0 on errors | all 14 read; TemporaryDirectory+addCleanup; no weak test |
| agent-pipeline/tools/tests/test_plan_wiring_step.py | keep | 5 tests assert orphan-check step present after tools-check only when wiring_dirs is non-empty, script agent, DONE verdict set, command flags | all 5 read; mocked audit_base; no weak test |
| agent-pipeline/tools/tests/test_pr_base_pages.py | keep | exact page lists and error text | all read; no weak test |
| agent-pipeline/tools/tests/test_pr_body.py | keep | 4 tests assert exact body lines (goal, outcomes, gates, audits, cost, skip), no machine path, 'not recorded' for missing records | all 4 read; tempdir+addCleanup; no weak test |
| agent-pipeline/tools/tests/test_pr_checkruns.py | keep | 15 tests assert paginated reads, endpoint args, fail-closed CiReadError cases, red/pending naming and optional skip | all 15 read; fake gh runner; no weak test |
| agent-pipeline/tools/tests/test_pr_findings.py | keep | 31 tests assert new/old split, off-status skip, fail-closed blocks, dependabot/secret locations, git-missing fallback, bot review-comment dedupe | all 31 read; fake gh, git routed through fake; weak: test_alert_urls_and_blocked_text is a pure helper, mutation pr_findings.blocked_text drop :line: red, reverted |
| agent-pipeline/tools/tests/test_pr_findings_audit.py | keep | 8 tests assert alerts filtered to changed files, none/no-PR/no-remote/read-error/bad-reply notes with exit 0, VERDICT line, script-by-path startup | all 8 read; mocked pr_alerts, patches stopped by addCleanup; no weak test |
