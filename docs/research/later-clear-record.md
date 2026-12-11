# Later-clear record: status of items 1 to 37

Each row gives one item of the open-items list, its status (fixed, already fixed or not a defect), and evidence: the commit that fixed it and the tracked test file that guards it.

| # | Item | Status | Evidence |
|---|------|--------|----------|
| 1 | Fixer for every project | fixed | 75b9d816 (fixer launch from the shared driver); `agent-pipeline/tools/tests/test_fixer_launch.py` (a temp repo without a pipeline_auto script gets a fixer on a block); CI log tail in 2a38e454 |
| 2 | Reviewers and audits ask about other projects | fixed | 94568802; `agent-pipeline/tools/tests/test_agent_shared_project.py`; gate for shared wiring in 9d696ec5, `agent-pipeline/tools/tests/test_shared_wiring.py` |
| 3 | shellcheck and hadolint in the dev check | fixed | 67d0ec18 (pinned lint tools run by the check target); `agent-pipeline/tools/tests/test_lint_tools.py` |
| 4 | PR-ready red on a green head | fixed | eb01ac56 (CI of the pushed head, sha named in red texts); `agent-pipeline/tools/tests/test_pr_ready_head.py`; log tail in 2a38e454, `agent-pipeline/tools/tests/test_pr_ci_log_tail.py` |
| 5 | PR description without Cost and Gates sections | fixed | aff46c24; `agent-pipeline/tools/tests/test_pr_body.py` |
| 6 | Bot review comment reading dropped from the findings gate | fixed | 6c2e43e8; `agent-pipeline/tools/tests/test_pr_findings.py` |
| 7 | Unresolved PR comments as audit input | fixed | ede295b5 (review threads in the pr-alerts audit file); `agent-pipeline/tools/tests/test_pr_findings_audit.py` |
| 8 | Local squash starts no tools script after the squash | already fixed | ce3a9fa7 (in-process squash); `agent-pipeline/tools/tests/test_local_merge.py` |
| 9 | Finish phase carries the UI flag | fixed | 702a6ef6 (plan check sets the ui flag only on a stage with a UI task); `agent-pipeline/tools/tests/test_plan_ui_flag_check.py` |
| 10 | Planner and agent rules from the retro | fixed | ceac701c (retro evidence, mutation, test root, end-to-end and CPU stress rules); `agent-pipeline/tools/tests/test_agent_rules_text.py` |
| 11 | Front-end Test line runs from the repository root | fixed | 7618dfbe (runner read in command position, config check); `agent-pipeline/tools/tests/test_plan_testroot_config.py`; 2d076577 (runner behind timeout, a shell -c string and a wrapper flag value is checked) |
| 12 | Tasks on one file need a depends chain | fixed | e168e558 (wave-chain check); `agent-pipeline/tools/tests/test_plan_wave_chain.py`; `agent-pipeline/tools/tests/test_plan_prereq.py` (e49ddee2) |
| 13 | Plan amend drops tasks | fixed | e168e558 (orphan-task error for a task file left out of TASKS.md); the commit that adds this record (tests that amend keeps the whole graph and fails loudly when a task file left it); `agent-pipeline/tools/tests/test_plan_amend.py` |
| 14 | Report-task Test lines with a relative output path | fixed | 1f277248 (report path problems); `agent-pipeline/tools/tests/test_plan_entry_paths.py` |
| 15 | Affected tests entries with prose, bare names or conftest | fixed | 1f277248; `agent-pipeline/tools/tests/test_plan_entry_paths.py` (prose around a path, bare name, conftest module are errors) |
| 16 | Shell operators in a Test line | fixed | ce3a9fa7 (each && part run as its own command, `and_parts`); 51529a2a (bare shell operators refused); `agent-pipeline/tools/tests/test_testrun.py`; `agent-pipeline/tools/tests/test_testrun_operators.py` |
| 17 | End-to-end gate matches wording only | fixed | 702a6ef6; `agent-pipeline/tools/tests/test_plan_ui_e2e.py` |
| 18 | No artificial load | fixed | ceac701c (agent rules); 068663cb (plan check, `agent-pipeline/tools/tests/test_plan_no_stress.py`); 0eb31663 (busy-loop guard, `agent-pipeline/tools/tests/test_cmd_guard_busyloop.py`); 2d076577 (a prefixed busy loop is denied) |
| 19 | Vibe dev ends with work and no report | fixed | d039ae47; `agent-pipeline/tools/tests/test_vibe_report_only.py` |
| 20 | Review blocks on report prose | fixed | 9e9cdde0; `agent-pipeline/tools/tests/test_brief_report_prose.py`; e4af3da8 (unverified claims), `agent-pipeline/tools/tests/test_plan_report_claims.py` |
| 21 | Dev cannot apply a retry note to its task file | fixed | c930c2e1; `agent-pipeline/tools/tests/test_retry_task_edit.py` |
| 22 | Vibe refuses a shell variable redirect with a wrong reason | fixed | a40449c4 (refusals of the same rule stop after two); `agent-pipeline/tools/tests/test_vibe_redirect_var.py`; `agent-pipeline/tools/tests/test_vibe_refusal_repeat.py` |
| 23 | Vibe-plan-reads audit leftovers | fixed | 0f0ca6ba (vibe confine split, work-dirs helper); `agent-pipeline/tools/tests/test_split_vibe_confine.py`; `agent-pipeline/tools/tests/test_vibe_refusal_repeat.py` (repeatable refusals) |
| 24 | Driver launch rule missed | fixed | 7a641f56 (launch form printed, launcher guard); `agent-pipeline/tools/tests/test_launch_form.py` |
| 25 | Background timeout kills the driver; stop signal not logged | fixed | 7a641f56 (stop signal name printed); `agent-pipeline/tools/tests/test_launch_form.py` (`test_stop_signal_name_is_printed_before_the_sessions_are_killed`); 185575c8 (stop signal line documented) |
| 26 | Stage moves the running pipeline | fixed | ad22c25a (pipeline-moved relaunch); `agent-pipeline/tools/tests/test_pipeline_moved.py`; b2101dc0 |
| 27 | BLOCKED parser makes asks from status lines | fixed | 5230e716; `agent-pipeline/tools/tests/test_ask_detail_lines.py` |
| 28 | Full gate set flow | fixed | 3f791eda and cc870438 (`docs/research/gate-flow.md`); 61627ebd (tree re-hashed before each gate); `agent-pipeline/tools/tests/test_pr_gates_repeat.py` |
| 29 | CI flake from processes the test did not start | fixed | 8eff18cd (wave preflight stubs gh); `agent-pipeline/tools/tests/test_wave_preflight.py`; c6e36185; `agent-pipeline/tools/tests/test_child_leak.py` |
| 30 | Path gate reads fixture step ids as worktree paths | fixed | 840580b6 (only the job's own task id is flagged); `agent-pipeline/tools/tests/test_gate_paths_own_id.py` |
| 31 | Test file imports repo_layout before the tools path | already fixed | ce3a9fa7 (the layout helper puts the tools dir on the path itself); `agent-pipeline/tools/tests/test_pipeline_auto_fixer.py` |
| 32 | Source guards run in task gates | fixed | deaec9bd; `agent-pipeline/tools/tests/test_gate_source_guards.py` |
| 33 | ptest home guard and the Claude launcher relink | fixed | fc306479; `agent-pipeline/tools/tests/test_ptest_home_unchanged.py` |
| 34 | Protected output names deny-list; taskgates name spelled out | fixed | 872b6cdb (taskgates name no longer spelled out); the commit that adds this record (protected names derived from the driver state file constants); `agent-pipeline/tools/tests/test_output_protected_names.py` |
| 35 | Local-model-down fallbacks | fixed | bb94f06d (context fallback), `agent-pipeline/tools/tests/test_context_fallback.py`; 7dda7520, `agent-pipeline/tools/tests/test_phase_context_local_down.py`; dc62a87d, `agent-pipeline/tools/tests/test_local_model_fallback_gaps.py` |
| 36 | Web-check skip globs as a setting | fixed | 76682876; `agent-pipeline/tools/tests/test_web_check_skip.py` (`web_check_skip_paths` key) |
| 37 | Security nits: root temp home, ConnectPort 443, symlinked state dir | fixed | ec6d4513; `agent-pipeline/tools/tests/test_entrypoint_root_home.py`; `agent-pipeline/tools/tests/test_run_firewall.py`; `agent-pipeline/tools/tests/test_run_home.py` |

## Lines to remove from the notes file

Entries covered only by the rows above. Quoted: first words of each entry.

- "vibe-plan-reads audit leftovers" (23)
- "FINISH PHASE CARRIES THE UI FLAG" (9)
- "PLANNER RULES FROM THE retry-hardening RETRO" (10)
- "A planner wrote a Test line that runs a front-end test command" (11)
- "SKIP merge-w3-2" (12)
- "CI FLAKE (auto-fixer pr-ready)" (29)
- "REPORT-TASK TEST LINES" (14)
- "plan cause: task text with prose in 'Affected tests:'" (15)
- "PLAN AMEND DROPS TASKS" (13)
- "PLAN LINES WITH PROSE OR BARE NAMES" (15)
- "AFFECTED LIST NAMES conftest.py" (15)
- "DEV CANNOT APPLY A RETRY NOTE TO ITS OWN TASK FILE" (21)
- "VIBE REFUSES A SHELL VARIABLE REDIRECT TARGET" (22)
- "VIBE DEV ENDS WITH WORK COMMITTED BUT NO REPORT FILE" (19)
- "ADDENDUM TO THE NO-REPORT VIBE LINE" (19)
- "DOUBLE-CHECK THE FLOW OF THE FULL GATE SET" (28)
- "DRIVER LAUNCH RULE MISSED" (24)
- "pipeline (public-image, phase 03): BLOCKED parser" (27)
- "TEST LINE WITH `&&`" (16)
- "STAGE MOVES THE RUNNING PIPELINE" (26)
- "REVIEW BLOCKS ON REPORT PROSE" (20)
- "DEV REPORT BODY EMPTY" (20)
- "PATH GATE READS FIXTURE STEP IDS" (30)
- "TEST FILE IMPORTS repo_layout BEFORE THE TOOLS PATH" (31)
- "LOCAL SQUASH STARTS A TOOLS SCRIPT AFTER THE SQUASH" (8)
- "BACKGROUND TIMEOUT KILLS DRIVER" (25)
- "E2E GATE MATCHES WORDING ONLY" (17)
- "NO ARTIFICIAL LOAD" (18)
- "review findings left after 2 rounds" (34)
- "IMPROVE THE LOCAL-MODEL-DOWN FALLBACKS" (35)
- "the web check went stale" (36)
- "lead skipped audit-sec-3" (37)
- "IMPROVE THE PR DESCRIPTION" (5)
- "test subprocess env without HOME" (32)
- "ptest's home guard reported" (33)
- "CI runs shellcheck and hadolint" (3)
- "FIXER FOR EVERY PROJECT" (1)
- "REVIEWERS AND AUDITS MISSED A ONE-PROJECT FEATURE" (2)
- "DROP BOT REVIEW COMMENT READING FROM THE FINDINGS GATE" (6)
- "UNRESOLVED PR COMMENTS ARE AUDIT INPUT" (7)
- "PR-READY REPORTED CI RED ON A GREEN HEAD" (4)

## Keep

Not covered by a row.

- "driver stop with no cause"
- "task test line misses test files the developer changed"
- "AFFECTED LIST NAMES A TEST ptest CANNOT RUN"
- "report-type task with a work-folder output"
- "acceptance checklist items that no task produces"
- "changelog file name only half configurable"
- "retry --verify report names no mutation"
- "UI end-to-end audit step fails on a finish phase"
- "fix tasks added mid-run"
- "PR check step counts cancelled CI jobs"
- "retry --verify cannot clear a reviewer tries used ask"
- "re-audit runs after the merge"
- "audit sessions hit their turn cap"
- "the planner cannot finish a feature plan"
## Acceptance item: pipeline changes work in a repo with no claude-safe files

Checked on 2026-12-11. The stage head was extracted with `git archive HEAD agent-pipeline` into an empty folder, and `git init` made that folder a repository of its own. It held no `run.sh`, `entrypoint.sh`, `scripts/`, `pipeline.json` or `CLAUDE.md`. The test files that the stage added or changed (`git diff --name-only ce3a9fa7 HEAD -- 'agent-pipeline/tools/tests/test_*.py'`, 62 files) then ran there with `agent-pipeline/tools/ptest.py`.

Result for the 58 files that test the pipeline: `58 files, 0 failed, 0 tests skipped`.

The other 4 files fail there because each one runs a file of the claude-safe product, which is not part of the shared pipeline:

| Test file | claude-safe file it runs |
|-----------|--------------------------|
| `test_lint_tools.py` | `scripts/lint-tools.sh` |
| `test_run_home.py` | `run.sh` |
| `test_run_firewall.py` | `entrypoint.sh` |
| `test_entrypoint_root_home.py` | `entrypoint.sh` |

Many of these tests do not name the "other repository" case, but they build their own input and read nothing of claude-safe. Examples: `test_vibe_report_only.py`, `test_web_check_skip.py`, `test_pipeline_moved.py` and `test_pr_ready_head.py` use temporary folders or repositories; `test_pr_findings.py` uses a fake command runner and a placeholder repository path; `test_pr_ci_log_tail.py` and `test_ptest_home_unchanged.py` use temporary folders.

This was a one-time check. No gate repeats it.
