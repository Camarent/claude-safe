# Runtime gate, git, PR and release decisions

Text and order decisions in the gate, git, PR and release modules that change a gate, merge, PR or release route. Report-verdict reads (branch-cleanup `DONE`) sit in `runtime-report-marks.md`, not here.

| path:line | symbol | kind | decides | field | phase | status |
|---|---|---|---|---|---|---|
| agent-pipeline/tools/pipeline/preflight.py:31 | NEEDS_RE | regex | which tools, files and gh scopes a start probes | Needs: line of the task brief | 04-task-covers | open |
| agent-pipeline/tools/pipeline/preflight.py:52 | mode_lines | regex | which repo paths get a file mode before the merge | Mode: line of the task brief | 04-task-covers | open |
| agent-pipeline/tools/pipeline/scopeguard.py:27 | unplanned | string | which changed files count as outside the task scope | task brief text that names the path | 04-task-covers | open |
| agent-pipeline/tools/pipeline/scopeguard.py:18 | _allowed | regex | which changed test and doc files are no scope finding | predicted path stems and test name pattern | 04-task-covers | open |
| agent-pipeline/tools/pipeline/worktree.py:375 | _wants_nested | string | whether a nested repo gets a real worktree for the task | task brief text that names the nested repo | 04-task-covers | open |
| agent-pipeline/tools/pipeline/worktree_merge.py:258 | task_predicted | regex | the predicted set that the scope and merge checks read | Predicted paths of the task brief | 04-task-covers | open |
| agent-pipeline/tools/pipeline/worktree_marks.py:106 | _plan_paths | regex | which nested repos the stage plan names | stage plan .md files and job manifest | 04-task-covers | open |
| agent-pipeline/tools/pipeline/pr_release.py:26 | _explicit_level | regex | release bump level raised by a release line | release: line of the stage and phase TASKS.md | 04-task-covers | open |
| agent-pipeline/tools/pipeline/pr_release.py:72 | _goal_version | regex | release version the owner named | vX.Y.Z in the first lines of the feature Plan.md | 04-task-covers | open |
| agent-pipeline/tools/pipeline/pr_release.py:52 | _due_level | string | whether a release is due and at which level | merged PR title type from the stage pr-title line | 04-task-covers | open |
| agent-pipeline/tools/pipeline/pr_base.py:86 | _merge_title | regex | PR title and goal text of a stage, read by release and merge | pr-title and Goal lines of the stage prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/gate_mode.py:15 | header_modes | regex | gate modes a script header lists | none: lint of human-written script header prose as prose, not a route | - | keep |
| agent-pipeline/tools/pipeline/gate_mode.py:20 | subcommand_modes | regex | gate modes a script header gives one subcommand | none: lint of human-written script header prose as prose, not a route | - | keep |
| agent-pipeline/tools/pipeline/phases_publish.py:67 | _republish_brief | regex | which URLs of the PUBLISH line get a build recipe in the republish brief | PUBLISH line of the stage prose | 04-task-covers | open |
| agent-pipeline/tools/pipeline/commit_subject.py:5 | REVERT_RE | regex | whether a git revert subject is checked by its quoted text | none: git's own revert subject format, tool output | - | keep |
| agent-pipeline/tools/pipeline/commit_subject.py:15 | subject_ok | regex | commit subject grammar check before a commit | none: checks a subject the pipeline builds, not prose | - | keep |
| agent-pipeline/tools/pipeline/worktree_merge.py:234 | subject_ok | regex | commit subject grammar check before a merge commit | none: checks a subject the pipeline builds, not prose | - | keep |
| agent-pipeline/tools/pipeline/pr_base.py:83 | TITLE_RE | regex | PR title grammar check | none: checks a PR title the pipeline builds, not prose | - | keep |
| agent-pipeline/tools/pipeline/pr_checkruns.py:77 | _is_success | string | whether a check run counts as passed | none: GitHub check-run status and conclusion enums | - | keep |
| agent-pipeline/tools/pipeline/pr_checkruns.py:95 | red | string | which check runs are red | none: GitHub check-run conclusion enum | - | keep |
| agent-pipeline/tools/pipeline/pr_checkruns.py:109 | pending | string | which check runs are still pending | none: GitHub check-run status enum | - | keep |
| agent-pipeline/tools/pipeline/pr_land.py:223 | _green | string | whether a PR rollup is green | none: GitHub rollup status and conclusion enums | - | keep |
| agent-pipeline/tools/pipeline/pr_land.py:230 | _red | string | whether a PR rollup is red | none: GitHub rollup status and conclusion enums | - | keep |
| agent-pipeline/tools/pipeline/pr_wait.py:51 | queued_unstarted | string | which runs are queued and not started | none: GitHub run status enum | - | keep |
| agent-pipeline/tools/pipeline/pr_ops.py:284 | _idle | string | whether a branch has nothing to push or merge | none: git rev-list count and GitHub PR state enum | - | keep |
| agent-pipeline/tools/pipeline/pr_checks.py:169 | _failed_names | regex | failed test names in a CI log | none: failed-test lines of CI log output, tool format | - | keep |
| agent-pipeline/tools/pipeline/pr_checks.py:314 | HEAD_BEHIND_TEXT | string | whether a squash refusal means the PR head is behind | none: gh refusal text, tool output format | - | keep |
| agent-pipeline/tools/pipeline/pr_findings.py:27 | _http_status | regex | HTTP status of a failed gh read | none: HTTP status line of gh output, tool format | - | keep |
| agent-pipeline/tools/pipeline/pr_mode.py:47 | parse_remote | regex | owner and repo of the origin remote | none: git remote URL format, tool output | - | keep |
| agent-pipeline/tools/pipeline/pr_mode.py:79 | git_too_old | regex | whether the git version is too old | none: git version output, tool format | - | keep |
| agent-pipeline/tools/pipeline/pr_body.py:64 | _goal_and_tasks | string | goal and task lines of the PR body | none: builds PR body text, changes no route | - | keep |
| agent-pipeline/tools/pipeline/pr_ready.py:44 | _red | string | whether a CI check run set counts as red | none: gh output text "no checks reported", tool output format | - | keep |
| agent-pipeline/tools/pipeline/pr_ready.py:69 | ready_text | string | whether the checks are read again before the CI note is written | none: gh output text "no checks reported", tool output format | - | keep |
| agent-pipeline/tools/pipeline/ci_drift.py:59 | ci_run_lines | regex | run commands read from the CI workflow | none: GitHub Actions YAML format, not prose | - | keep |
| agent-pipeline/tools/pipeline/ci_drift.py:98 | _covered | string | whether a CI command is covered by a local gate | none: compares command text with the configured local gates | - | keep |
| agent-pipeline/tools/pipeline/gate_paths.py:59 | _job_task_id | regex | task id of a job branch | none: job branch name the pipeline writes | - | keep |
| agent-pipeline/tools/pipeline/gate_paths.py:68 | _is_flagged | string | whether a test fixture literal marks a test path dependent | none: string literals of Python test code read by ast | - | keep |
| agent-pipeline/tools/pipeline/gate_mode.py:9 | mode_of | regex | gate mode of a gate command | none: configured gate command text, not prose | - | keep |
| agent-pipeline/tools/pipeline/branches.py:122 | _known_red_ids | regex | whether a red base gate is a known red | none: pytest FAILED line format matched against known ids passed in | - | keep |
| agent-pipeline/tools/pipeline/worktree_marks.py:161 | marker_state | string | whether a merged marker still matches the job heads | none: the pipeline's own marker JSON and job heads, not prose | - | keep |
| agent-pipeline/tools/pipeline/worktree_marks.py:61 | _base_deleted_all | string | whether a merge conflict list is a base deletion | none: git merge output CONFLICT line format | - | keep |
| agent-pipeline/tools/pipeline/worktree_merge.py:382 | merge | string | outcome word per repo of a merge | none: outcome word the pipeline writes per repo | - | keep |
| agent-pipeline/tools/pipeline/gitx.py:115 | added_lines | regex | added lines of a git diff | none: git diff format, tool output | - | keep |
| agent-pipeline/tools/pipeline/release_changelog.py:16 | _group | regex | changelog group of a commit subject | none: commit subjects the pipeline wrote | - | keep |
| agent-pipeline/tools/pipeline/release_changelog.py:48 | insert | regex | where a new changelog section goes | none: changelog heading format the release step writes | - | keep |
| agent-pipeline/tools/pipeline/release_files.py:71 | _matches | regex | version spans in a configured version file | none: configured version-file pattern over repo files | - | keep |
| agent-pipeline/tools/pipeline/pr_release.py:265 | _already_released | regex | whether a release is already tagged | none: semver and tag ref formats the release step writes | - | keep |
| agent-pipeline/tools/pipeline/public_words.py:168 | _hits | regex | banned words found in a public text | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/pipeline/gate_source_guards.py:14 | _changes_test | string | whether the source guard gate runs for a changed test file | none: changed file names from git diff, not prose | - | keep |
| agent-pipeline/tools/pipeline/configuration/pr_gates.py:34 | FAILED_TEST_RE | regex | which CI log lines name a failed test | none: CI log tool output format | - | keep |
| agent-pipeline/tools/pipeline/configuration/pr_gates.py:47 | CI_ONLY_RE | regex | which CI run lines can never run locally | none: command text of the CI workflow file | - | keep |
| agent-pipeline/tools/pipeline/configuration/pr_gates.py:50 | CI_SHELL_SETTING_RE | regex | which CI run lines only set up the shell | none: command text of the CI workflow file | - | keep |
| agent-pipeline/tools/pipeline/configuration/pr_gates.py:58 | ENV_OUTPUT_RE | regex | whether a red local CI line is an environment failure | none: command output text, tool format | - | keep |
| agent-pipeline/tools/pipeline/configuration/pr_gates.py:60 | ANSI_CODE | regex | colour codes removed before a CI log line is read | none: CI log tool output format | - | keep |
| agent-pipeline/tools/pipeline/configuration/pr_gates.py:61 | CONTROL_CHAR | regex | control characters removed before a CI log line is read | none: CI log tool output format | - | keep |
| agent-pipeline/tools/pipeline/gate_mode.py:28 | text_header | string | which script lines count as its header | none: script source format | - | keep |
| agent-pipeline/tools/pipeline/pr_release.py:199 | _version_bump | regex | whether a half-done bump is completed or a new one planned | none: commit subject the release step writes | - | keep |
| agent-pipeline/tools/pipeline/pr_release.py:65 | _no_release_note | regex | title type named in the no-release note | none: note text only, from the pr-title line | - | keep |
| agent-pipeline/tools/pipeline/pr_release.py:126 | _bump | regex | whether the current version is semver before it is raised | none: version hook output format | - | keep |
| agent-pipeline/tools/pipeline/pr_release.py:344 | _release | regex | whether the version is valid before a release | none: version hook output format | - | keep |
| agent-pipeline/tools/pipeline/pr_release.py:304 | _previous_tag | regex | which tag is the previous release | none: tag names the release step writes | - | keep |
| agent-pipeline/tools/pipeline/pr_release.py:275 | _merged_sha | string | whether the merged commit of the PR is known | none: GitHub PR state enum | - | keep |
| agent-pipeline/tools/pipeline/release_files.py:23 | _SEMVER | regex | version format check of a release | none: semver format of the configured version files | - | keep |
| agent-pipeline/tools/pipeline/release_changelog.py:9 | TITLE_TYPE | regex | type and text of a commit subject | none: commit subjects the pipeline wrote | - | keep |
| agent-pipeline/tools/pipeline/gate_artifacts.py:26 | _inside | string | whether an artifact path stays inside its root | none: file system paths | - | keep |
| agent-pipeline/tools/pipeline/gate_artifacts.py:55 | _glob_match | string | which artifact paths a configured glob matches | none: configured glob over file paths | - | keep |
| agent-pipeline/tools/pipeline/gate_artifacts.py:89 | _task_run_folders | string | which run folders belong to a task | none: folder names the pipeline writes | - | keep |
| agent-pipeline/tools/pipeline/gate_paths.py:19 | _changed_tests | string | which changed files are tests to scan | none: changed file names from git | - | keep |
| agent-pipeline/tools/pipeline/gate_paths.py:15 | PATH_DEPENDENT | regex | test literals that depend on the task id or job path | none: string literals of Python test code | - | keep |
| agent-pipeline/tools/pipeline/gate_paths.py:51 | _is_fixture_step_id | regex | whether a task id match is a fixture id | none: string literals of Python test code | - | keep |
| agent-pipeline/tools/pipeline/ci_drift.py:12 | RUN_RE | regex | which workflow lines are run commands | none: GitHub Actions YAML format | - | keep |
| agent-pipeline/tools/pipeline/ci_drift.py:15 | HEREDOC_RE | regex | where a heredoc starts in a run block | none: shell syntax of the workflow file | - | keep |
| agent-pipeline/tools/pipeline/ci_drift.py:22 | _logical | string | which run lines are joined into one command | none: shell syntax of the workflow file | - | keep |
| agent-pipeline/tools/pipeline/ci_drift.py:103 | _never_local | regex | whether a CI command is excluded from drift | none: command text of the CI workflow file | - | keep |
| agent-pipeline/tools/pipeline/ci_drift.py:108 | _uncovered | string | whether a CI command is ignored by the configured list | none: compares command text with configured ignores | - | keep |
| agent-pipeline/tools/pipeline/pr_checks.py:265 | _red_ci_line | regex | whether a red local CI line is skipped as environment | none: command output text, tool format | - | keep |
| agent-pipeline/tools/pipeline/pr_checks.py:357 | _checks_wait | string | whether a failed checks read means no checks | none: gh output text, tool format | - | keep |
| agent-pipeline/tools/pipeline/pr_wait.py:74 | ci_wait | string | whether all runs are finished | none: GitHub run status enum | - | keep |
| agent-pipeline/tools/pipeline/pr_wait.py:109 | mergeable_read | string | whether mergeability is known yet | none: GitHub mergeable enum | - | keep |
| agent-pipeline/tools/pipeline/pr_checkruns.py:82 | settled_actions | string | which Actions runs are unfinished | none: GitHub app slug and status enums | - | keep |
| agent-pipeline/tools/pipeline/pr_base.py:64 | _landed | string | whether the stage PR is merged | none: GitHub PR state enum | - | keep |
| agent-pipeline/tools/pipeline/pr_ops.py:167 | _open_pr | string | whether an empty branch gets no PR | none: git rev-list count | - | keep |
| agent-pipeline/tools/pipeline/pr_ops.py:193 | stage_pr_merged | string | whether the newest stage PR is merged | none: GitHub PR state enum | - | keep |
| agent-pipeline/tools/pipeline/pr_ops.py:323 | _merge | string | whether a PR is already merged | none: GitHub PR state enum | - | keep |
| agent-pipeline/tools/pipeline/pr_ops.py:362 | _mergeable_gate | string | whether a conflicting PR stops the merge | none: GitHub mergeable enum | - | keep |
| agent-pipeline/tools/pipeline/pr_ops.py:294 | _empty | string | whether a stage branch has no commits | none: git rev-list count | - | keep |
| agent-pipeline/tools/pipeline/pr_ops.py:233 | skipped_notes | string | which skip events are listed in the PR text | none: event kind enum of the log | - | keep |
| agent-pipeline/tools/pipeline/pr_mode.py:66 | origin_parts | string | whether the origin remote is a URL or a local path | none: git remote URL format | - | keep |
| agent-pipeline/tools/pipeline/gitx.py:88 | _ESCAPE_RE | regex | escapes of a quoted git path | none: git path quoting, tool output | - | keep |
| agent-pipeline/tools/pipeline/gitx.py:107 | _diff_path | string | whether a diff path is quoted | none: git diff format, tool output | - | keep |
| agent-pipeline/tools/pipeline/preflight.py:117 | _probe_need | string | which probe a parsed need runs | none: need kind parsed by NEEDS_RE, its open row is above | - | keep |
| agent-pipeline/tools/pipeline/prepare_checks.py:40 | BLOCK_RE | regex | where the audit-tools block is | none: fenced block format of the audit file | - | keep |
| agent-pipeline/tools/pipeline/prepare_checks.py:41 | ASSIGN_RE | regex | which tokens of a gate command are env assignments | none: configured command text, shell syntax | - | keep |
| agent-pipeline/tools/pipeline/prepare_checks.py:91 | REDIRECT_RE | regex | which tokens of a gate command are redirects | none: configured command text, shell syntax | - | keep |
| agent-pipeline/tools/pipeline/prepare_checks.py:142 | toolchain_problems | string | which modules of a gate command are checked | none: configured command tokens | - | keep |
| agent-pipeline/tools/pipeline/public_words.py:19 | _NAME_TOKEN | regex | which words are compared with private name hashes | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/pipeline/public_words.py:20 | _ROOT_OUTSIDE_CLAUDE | regex | whether a public text names a private path | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/pipeline/worktree_marks.py:18 | _git_version | regex | git version | none: git version output, tool format | - | keep |
| agent-pipeline/tools/pipeline/worktree_marks.py:88 | _untracked_skipped | string | which untracked lines are not dirt | none: git status output format | - | keep |
| agent-pipeline/tools/pipeline/worktree_marks.py:161 | _same_head | string | whether a recorded merge head is the current head | none: commit ids from git | - | keep |
| agent-pipeline/tools/pipeline/worktree_merge.py:349 | _predicted | string | whether an edited file is in the predicted set | none: git file paths against the parsed set, its open row is task_predicted | - | keep |
| agent-pipeline/tools/pipeline/worktree_merge.py:142 | empty_job | string | whether a job branch has no commits | none: git rev-list count | - | keep |
| agent-pipeline/tools/pipeline/worktree_refresh.py:37 | refresh | string | whether a worktree is behind its base | none: git rev-list count | - | keep |
| agent-pipeline/tools/pipeline/worktree_refresh.py:144 | _tracked_edits | string | which status lines are tracked edits | none: git status output format | - | keep |
| agent-pipeline/tools/pipeline/worktree_base.py:39 | _looks_like_repo | string | whether a .git file marks a repo | none: git file format | - | keep |
| agent-pipeline/tools/pipeline/worktrees.py:60 | deliverable_texts | string | which changed files the pre-review reads | none: file extension against configured list | - | keep |
| agent-pipeline/tools/pipeline/worktree.py:292 | _check_named_dirs | regex | whether the start stops because a named nested repo has no git repo | task brief text that names the nested folder | 04-task-covers | open |
| agent-pipeline/tools/pipeline/branches.py:109 | _solo_rerun | regex | which failed tests rerun alone | none: tool output format | - | keep |
| agent-pipeline/tools/pipeline/branches.py:147 | _log_known_red | string | whether a newline goes before the appended known-red note | none: own file format of this module | - | keep |
| agent-pipeline/tools/pipeline/branches.py:188 | released | string | whether the branch cleanup already ran | none: verdict and task fields of the event log | - | keep |
| agent-pipeline/tools/pipeline/ci_clean.py:23 | _inside | string | whether a folder is inside the CI root | none: path or name match, no prose fact | - | keep |
| agent-pipeline/tools/pipeline/ci_clean.py:43 | _prune_empty_parents | string | how far empty parent folders are removed | none: path or name match, no prose fact | - | keep |
| agent-pipeline/tools/pipeline/ci_drift.py:48 | _track_block | regex | which compound shell block a command opens or closes | none: shell syntax | - | keep |
| agent-pipeline/tools/pipeline/commit_subject.py:12 | policy | regex | which commit subjects pass the policy | none: conventional commit format | - | keep |
| agent-pipeline/tools/pipeline/gate_paths.py:16 | JOB_TASK_ID | regex | the task id of a job branch name | none: branch name format of the pipeline | - | keep |
| agent-pipeline/tools/pipeline/gate_paths.py:87 | _file_findings | regex | which lines of a changed file are gate findings | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/pipeline/gitx.py:93 | unquote_path | regex | how a quoted git path is decoded | none: git output or path format | - | keep |
| agent-pipeline/tools/pipeline/pr_body.py:28 | WORK_PATH | regex | which work paths are cut from the PR body | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/pipeline/pr_body.py:29 | ITEM_NUMBER | regex | which item tags are cut from the PR body | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/pipeline/pr_body.py:32 | TASK_ID | regex | which task ids are cut from the PR body | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/pipeline/pr_body.py:33 | WORKSPACE_PATH | regex | which workspace paths are cut from the PR body | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/pipeline/pr_body.py:40 | _home_path | regex | which home paths are cut from the PR body | none: path or name match, no prose fact | - | keep |
| agent-pipeline/tools/pipeline/pr_body.py:58 | _scrub | regex | which internal names are cut from the PR body | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/pipeline/pr_body.py:94 | _record_text | regex | how a record line reads in the PR body | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/pipeline/pr_body.py:81 | _plan_goal | string | which Plan.md section is the PR goal | none: own file format of this module | - | keep |
| agent-pipeline/tools/pipeline/pr_body.py:123 | _newest_section | string | which CHANGELOG section goes into the PR body | none: CHANGELOG heading format | - | keep |
| agent-pipeline/tools/pipeline/pr_body.py:136 | _effects | string | which added diff lines count as effects | none: git output or path format | - | keep |
| agent-pipeline/tools/pipeline/pr_checks.py:158 | _quoted | regex | how check output is quoted in a report | none: tool output format | - | keep |
| agent-pipeline/tools/pipeline/pr_findings_brief.py:17 | _enclosing_symbol | string | whether a finding gets an enclosing symbol name | none: path or name match, no prose fact | - | keep |
| agent-pipeline/tools/pipeline/pr_mode.py:30 | derived | string | whether the stage branch name is derived from the feature | none: placeholder in the branch setting | - | keep |
| agent-pipeline/tools/pipeline/pr_ops.py:148 | _ends | regex | how credentials are masked in a report | none: tool output format | - | keep |
| agent-pipeline/tools/pipeline/pr_ops.py:405 | _no_push_note | string | whether a PR verb is skipped without origin or after merge | none: tool output format | - | keep |
| agent-pipeline/tools/pipeline/pr_ops.py:434 | _pr_step | string | which PR step runs for the verb and state | none: command line argument of the pipeline tool | - | keep |
| agent-pipeline/tools/pipeline/pr_ops.py:464 | run | string | which PR operation runs | none: command line argument of the pipeline tool | - | keep |
| agent-pipeline/tools/pipeline/pr_release.py:86 | _PIN | regex | which version pins a manifest holds | none: manifest syntax | - | keep |
| agent-pipeline/tools/pipeline/pr_release.py:119 | _rewrite_pins | regex | how version pins are rewritten on release | none: manifest syntax | - | keep |
| agent-pipeline/tools/pipeline/pr_release.py:135 | _generic_hook | string | which release hook operation is served | none: command line argument of the pipeline tool | - | keep |
| agent-pipeline/tools/pipeline/pr_release.py:328 | _github_release | string | which CHANGELOG section is the release note | none: CHANGELOG heading format | - | keep |
| agent-pipeline/tools/pipeline/preflight.py:41 | needs_lines | regex | which tools, files and scopes the preflight checks | none: Needs header key of the task file | - | keep |
| agent-pipeline/tools/pipeline/prepare_checks.py:49 | malformed_audit_lines | regex | which audit.md block is checked | none: own file format of this module | - | keep |
| agent-pipeline/tools/pipeline/prepare_checks.py:55 | malformed_audit_lines | string | which audit lines are skipped as blank or comment | none: own file format of this module | - | keep |
| agent-pipeline/tools/pipeline/prepare_checks.py:106 | _segments | regex | how a shell command splits into segments | none: shell syntax | - | keep |
| agent-pipeline/tools/pipeline/prepare_checks.py:118 | _command_of | regex | which word of a segment is the command | none: shell syntax | - | keep |
| agent-pipeline/tools/pipeline/prepare_checks.py:125 | _first_words | string | whether a command has a substitution | none: shell syntax | - | keep |
| agent-pipeline/tools/pipeline/prepare_repo.py:47 | _eol | string | which line ending a written file gets | none: line ending of the file itself | - | keep |
| agent-pipeline/tools/pipeline/prepare_repo.py:57 | _missing | string | which ignore entries are added | none: gitignore syntax | - | keep |
| agent-pipeline/tools/pipeline/prepare_repo.py:72 | _append | string | which blank line goes before appended text | none: line ending of the file itself | - | keep |
| agent-pipeline/tools/pipeline/prepare_repo.py:91 | _lang_ignores | string | which ignore entries are dropped for tracked folders | none: path or name match, no prose fact | - | keep |
| agent-pipeline/tools/pipeline/prepare_repo.py:150 | _add_worktrees | regex | whether the worktrees key is written to pipeline.json | none: JSON file the tool edits | - | keep |
| agent-pipeline/tools/pipeline/prepare_repo.py:154 | _add_worktrees | string | how the new key joins the JSON object | none: JSON file the tool edits | - | keep |
| agent-pipeline/tools/pipeline/prepare_repo.py:201 | _conventions_section_missing | regex | whether the conventions doc section is written | none: own heading that the tool writes | - | keep |
| agent-pipeline/tools/pipeline/prepare_repo.py:212 | _docs_section_missing | regex | whether the docs doc section is written | none: own heading that the tool writes | - | keep |
| agent-pipeline/tools/pipeline/public_words.py:66 | read_baseline | string | which baseline lines count | none: own file format of this module | - | keep |
| agent-pipeline/tools/pipeline/public_words.py:104 | rule_records | string | which files a public word rule skips | none: path or name match, no prose fact | - | keep |
| agent-pipeline/tools/pipeline/public_words.py:143 | _rule_hits | regex | which lines break a public word rule | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/pipeline/public_words.py:152 | _has_hashed_token | regex | which tokens are hashed against the word list | none: lint of prose as prose | - | keep |
| agent-pipeline/tools/pipeline/release_files.py:47 | _check_semver | regex | whether a release version is accepted | none: semantic version format | - | keep |
| agent-pipeline/tools/pipeline/worktree.py:278 | link_private | string | which private files are linked into a job worktree | none: path or name match, no prose fact | - | keep |
| agent-pipeline/tools/pipeline/worktree_base.py:33 | _exclude_link | string | whether a newline goes before an exclude entry | none: git exclude file format | - | keep |
| agent-pipeline/tools/pipeline/worktree_base.py:62 | nested_repos | string | which folders are nested repos | none: path or name match, no prose fact | - | keep |
| agent-pipeline/tools/pipeline/worktree_marks.py:120 | _names_repo | string | whether a path names a nested repo | none: path or name match, no prose fact | - | keep |
| agent-pipeline/tools/pipeline/worktree_marks.py:138 | dirty_report | string | which dirty files the report lists | none: git output or path format | - | keep |
| agent-pipeline/tools/pipeline/worktree_marks.py:185 | marked_merged | string | whether a job counts as merged | none: state value of the merge marker code | - | keep |
| agent-pipeline/tools/pipeline/worktree_marks.py:264 | review_pending | string | which jobs have a pending review | none: file suffix the pipeline writes | - | keep |
| agent-pipeline/tools/pipeline/worktree_merge.py:250 | _apply_modes | string | which file modes apply to a repo | none: path or name match, no prose fact | - | keep |
| agent-pipeline/tools/pipeline/worktree_merge.py:362 | _record_scope | string | which predicted paths are made relative | none: path or name match, no prose fact | - | keep |
| agent-pipeline/tools/pipeline/worktree_refresh.py:240 | _is_doc_path | string | whether a changed path is a doc | none: path glob list | - | keep |
| agent-pipeline/tools/pipeline/gate_record.py:145 | find_passed | order | which gate record answers a gate run | none: latest matching record of the gate log | - | keep |

Scanned: agent-pipeline/tools/pipeline/branches.py, agent-pipeline/tools/pipeline/ci_clean.py, agent-pipeline/tools/pipeline/ci_drift.py, agent-pipeline/tools/pipeline/commit_subject.py, agent-pipeline/tools/pipeline/configuration/pr_gates.py, agent-pipeline/tools/pipeline/gate_artifacts.py, agent-pipeline/tools/pipeline/gate_mode.py, agent-pipeline/tools/pipeline/gate_paths.py, agent-pipeline/tools/pipeline/gate_record.py, agent-pipeline/tools/pipeline/gate_secrets.py, agent-pipeline/tools/pipeline/gate_source_guards.py, agent-pipeline/tools/pipeline/gitx.py, agent-pipeline/tools/pipeline/merge_regen.py, agent-pipeline/tools/pipeline/pr_base.py, agent-pipeline/tools/pipeline/pr_body.py, agent-pipeline/tools/pipeline/pr_checkruns.py, agent-pipeline/tools/pipeline/pr_checks.py, agent-pipeline/tools/pipeline/pr_findings.py, agent-pipeline/tools/pipeline/pr_findings_audit.py, agent-pipeline/tools/pipeline/pr_findings_brief.py, agent-pipeline/tools/pipeline/pr_land.py, agent-pipeline/tools/pipeline/pr_mode.py, agent-pipeline/tools/pipeline/pr_ops.py, agent-pipeline/tools/pipeline/pr_ready.py, agent-pipeline/tools/pipeline/pr_release.py, agent-pipeline/tools/pipeline/pr_wait.py, agent-pipeline/tools/pipeline/phases_publish.py, agent-pipeline/tools/pipeline/preflight.py, agent-pipeline/tools/pipeline/prepare_checks.py, agent-pipeline/tools/pipeline/prepare_repo.py, agent-pipeline/tools/pipeline/public_words.py, agent-pipeline/tools/pipeline/release_changelog.py, agent-pipeline/tools/pipeline/release_files.py, agent-pipeline/tools/pipeline/scopeguard.py, agent-pipeline/tools/pipeline/worktree.py, agent-pipeline/tools/pipeline/worktree_base.py, agent-pipeline/tools/pipeline/worktree_check.py, agent-pipeline/tools/pipeline/worktree_marks.py, agent-pipeline/tools/pipeline/worktree_merge.py, agent-pipeline/tools/pipeline/worktree_refresh.py, agent-pipeline/tools/pipeline/worktree_repair.py, agent-pipeline/tools/pipeline/worktree_setup.py, agent-pipeline/tools/pipeline/worktrees.py, agent-pipeline/tools/pipeline/ops_preflight.py, agent-pipeline/tools/pipeline/gate_slots.py, agent-pipeline/tools/pipeline/gate_timing.py
