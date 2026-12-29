"""Per-project setting defaults (PROJECT_DEFAULTS), the security audit path and word lists and the auditor remit table."""

from .backlog_loop import BACKLOG_LOOP_DEFAULT, BACKLOG_LOOP_KEY
from .layout import PREFLIGHT_SOLO_DEFAULT
from .limits import PREREVIEW_SKIP_REVIEWER
from .pipeline_src import PIPELINE_SRC_DIR
from .planning import GENERATED_MARKER_RE
from .planning_affected import AFFECTED_SOURCE_ROOT
from .public import PUBLIC_ROOT_CLAUDE_DIR
from .tuning import GATE_SKIP_PATHS

WEB_CHECK_SKIP_KEY = "web_check_skip_paths"  # the PROJECT_DEFAULTS key below: changed-file globs (list of strings) that a commit after the web check may touch and keep its report current; [] = none

# the PROJECT_DEFAULTS key below: shell-style command (split with shlex, no shell) that takes screenshots into the folder;
# `{out}` is replaced by that folder; unset = no screenshot step
UI_SHOTS_CMD_KEY = "ui_shots_cmd"
# the PROJECT_DEFAULTS key below: output folder of the screenshot command, below the repo; unset = the stage work folder ui-shots
UI_SHOTS_DIR_KEY = "ui_shots_dir"
UI_SHOTS_DIR_DEFAULT = "ui-shots"  # folder under the stage work folder when ui_shots_dir is unset
# file-name globs of shared styling: a stage that changes one gives the ux-reviewer every screen, not only the changed ones
UI_SHARED_STYLE_GLOBS = ("*.css", "*.scss", "*.sass", "*.less", "*theme*", "*style*")
EMPTY_TEST_MARKER_DEFAULT = "# noassert:"  # a test with no assertion carries this marker and a reason on its def line or the line above
EMPTY_TEST_MARKER_MIN_LINE = 2  # first 1-based def line that has a line above it for the marker
EMPTY_TEST_FILE_RE = r"(?:^|/)(?:test_[^/]*|[^/]*_test)\.py$"  # test files: test_*.py and *_test.py, matched on the repo path
TEST_EXT_CLASS = {
    "py": "python",
    "ts": "javascript",
    "tsx": "javascript",
    "js": "javascript",
    "jsx": "javascript",
    "mjs": "javascript",
    "cjs": "javascript",
}  # extension -> runner class of a test file (testrun._changed_tests): a test file goes to the Test line runner only when its class matches the class of the file that runner's Test line names; an extension not listed is its own class

# per-project settings: <workspace>/pipeline.json overrides these defaults
# Opus sec audit runs only when the diff touches one of these (fnmatch on the repo path, or an added line matching SEC_AUDIT_CONTENT); `sec_audit_paths: ["*"]` = always.
SEC_AUDIT_PATHS = [
    "*auth*", "*login*", "*session*", "*secret*", "*token*", "*cred*", "*password*", "*crypt*", "*.env*", "*.pem",
    "*subprocess*", "*shell*", "*http*", "*server*", "*socket*", "*guard*", "*settings*", "*.json", "*.lock", ".git*", "*/.git*",
    "*.js", "*.ts", "Dockerfile*", "*/dockerfile*", "*.toml", "*hooks*", "*permission*", "*sandbox*",
    ".github/*", ".gitlab-ci*", "*compose*.y*ml", "*entrypoint*", "*install*.sh", "*deploy*", "*release*.sh",
]  # fmt: skip  # matched case-insensitively (path lowercased) with fnmatch
SEC_AUDIT_WORDS = (
    "net",
    "url",
    "path",
    "cmd",
    "exec",
)  # default list only: a word of the file's basename (split at non-alphanumerics), so `network.py` and `pathlib_x.py` do not hit but `exec_cmd.py` does
DOCS_WRITES = (
    "docs/",
    "CLAUDE.md",
)  # paths the final-docs writer edits (a trailing `/` = a folder): when the stage diff touches one, final-docs does not start beside the audits
SEC_CODE_EXTS = (
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".jsx",
    ".rs",
    ".go",
    ".c",
    ".cc",
    ".cpp",
    ".h",
    ".hpp",
    ".java",
    ".cs",
    ".rb",
    ".php",
    ".sh",
    ".kt",
    ".swift",
)  # the content scan reads these only (not docs)
SEC_AUDIT_CONTENT = (  # one alternative per reviewer escalation category; the `\b` binds only to the first group
    r"\b(subprocess|os\.system|Popen|exec[lv]?p?e?\(|eval\(|child_process|Command::new|shell=True|password|secret|api[_-]?key|token|https?://|socket|bind\(|chmod|os\.environ|getenv|innerHTML|dangerouslySetInnerHTML|pickle\.loads|yaml\.load|unsafe\s*\{|fetch\(|requests\.post|rmtree)"
    # path from input or outside the root; HTML, SQL, command text by concatenation
    r"|\.\./|os\.path\.join|<\w+>[\"']\s*\+|\bselect\b.+\bfrom\b|\binsert\s+into\b|[\"'](?:rm|bash|sh|curl|wget)\s[^\"']*[\"']\s*\+"
    # regex or parser fed external text; delete, overwrite or rename of data
    r"|\bre\.(?:search|match|fullmatch|compile|findall)\(|\.loads\(|fromstring\(|literal_eval\(|\.(?:remove|unlink|rename)\(|write_text\("
    # save format, schema, id or migration change; auth, secrets, network calls
    r"|\b(?:alter|create|drop)\s+table\b|schema|migrat|format_version|save_format|id_format|auth|urlopen\(|urllib\.request|httpx\."
)

# auditor remit: the topics (lowercase substrings) an auditor reviews from the Plan.md `## Acceptance checklist`; an item with none of them is not reviewed by that auditor.
# A role missing here (ux-reviewer) gets the whole checklist. pipeline.json `auditor_remit` replaces this table.
AUDITOR_REMIT = {
    "sec-auditor": ("secret", "dependenc", "private", "injection", "history"),
    "arch-auditor": ("architect", "code health", "duplicat", "dead code", "module boundar"),
}
REVIEWER_ENV_GATE = "gate"  # reviewer_env value: the reviewer gets the whole test_env of the gates
AUDITOR_MAX_TURNS = 40  # `claude --max-turns` for an auditor session (sec-auditor ran 64 turns, 116 tool calls, 57% of a phase's cost); pipeline.json `auditor_max_turns`, 0 = no cap
AUDITOR_MAX_LIST_FILES = (
    60  # most changed-file names an audit brief inlines; a longer list goes to a file the brief points to; pipeline.json `auditor_max_list_files`
)
AUDITOR_ESCALATE_MAX_TURNS = 80  # `--max-turns` of the Opus rerun after an auditor ESCALATE; pipeline.json `auditor_escalate_max_turns`, 0 = no cap
AUDITOR_DIFF_PART_CHARS = 24000  # chars of one diff slice file the auditors read (diff_slices.py); pipeline.json `auditor_diff_part_chars`
AUDITOR_DIFF_MAX_CHARS = (
    150000  # chars of the whole stage diff cut into slice files; a file past it is named as left out; pipeline.json `auditor_diff_max_chars`
)
AUDITOR_DIFF_PART_KEY = "auditor_diff_part_chars"  # the PROJECT_DEFAULTS key of the slice size
AUDITOR_DIFF_MAX_KEY = "auditor_diff_max_chars"  # the PROJECT_DEFAULTS key of the whole-diff size
REMIT_MATCH_CHARS = 30  # a report line names a checklist item when it holds the first this-many characters of the item text (case-insensitive)
GATE_TIME_WARN_DEFAULT = {"unit": 120, "merge": 300, "full": 540}  # seconds per gate kind; the `gate_time_warn_s` default
GATE_TIME_GROWTH_DEFAULT = {
    "baseline_s": {},
    "max_pct": 25,
}  # the `gate_time_growth` default: baseline_s {gate name: seconds} (empty = no check); max_pct = most a gate may grow over its baseline, in percent
MERGE_ONLY_TESTS_DEFAULT: list[str] = []  # the `merge_only_tests` default: test files only the merge gate runs
DB_FIXTURE_NOTICE_DEFAULT = "ptest: {count} db-fixture test(s) not run by ptest, e.g. {names}; run them with: scripts/dev.sh pytest {files}"  # the `db_fixture_notice` default: ptest's notice line; {count}, {names} (first ones shown), {files} (their test files) are filled in
HOME_GUARD_PATHS_DEFAULT: list[str] = [
    ".claude",
    ".local/bin",
    ".profile",
]  # the `home_guard_paths` default: the user's config paths a test run must not change
HOME_GUARD_IGNORE_DEFAULT = [
    ".claude/projects/*",
    ".claude/backups/*",
    ".claude/plugins/*",
    ".claude/shell-snapshots/*",
    ".claude/todos/*",
    ".claude/statsig/*",
    ".claude/sessions/*",
    ".claude/cache/*",
    ".claude/file-history/*",
    ".claude/logs/*",
    ".claude/paste-cache/*",
    ".claude/session-env/*",
    ".claude/telemetry/*",
    ".claude/history.jsonl",
    ".claude/lp-usage.jsonl",
    ".claude/.last-cleanup",
    ".claude/.last-update-result.json",
    ".claude/.credentials.json",
    f"{PUBLIC_ROOT_CLAUDE_DIR}/settings.json.bak",
    f"{PUBLIC_ROOT_CLAUDE_DIR}/paths.json",
    ".claude/.provision-backup",
    ".claude/.provision-manifest",
    ".claude/*/__pycache__/*.pyc",  # bytecode caches: any process running the installed tools rebuilds them (a sync prunes them first)
]  # the `home_guard_ignore` default: fnmatch globs (relative to $HOME) of files the running Claude session itself writes (fnmatch `*` crosses `/`, so a folder glob covers its whole tree)
HOME_GUARD_IGNORE_KEY = "home_guard_ignore"  # the PROJECT_DEFAULTS key below
HOME_GUARD_RELINK_DEFAULT = {
    ".local/bin/claude": ".local/share/claude/versions/*",
}  # the `home_guard_relink` default: a launcher path below $HOME -> fnmatch glob (relative to $HOME) of the link targets an updater may relink it to; any other change to it still fails the run
HOME_GUARD_RELINK_KEY = "home_guard_relink"  # the PROJECT_DEFAULTS key below
HOME_GUARD_PATHS_KEY = "home_guard_paths"  # the PROJECT_DEFAULTS key above: paths below $HOME that ptest proves unchanged
DEV_GATE_FULL_CMDS_DEFAULT = ["scripts/dev.sh cov", "scripts/dev.sh gate"]  # the `dev_gate_full_cmds` default: the dev gate's full commands
DEV_GATE_REPEAT_MAX_DEFAULT = 1  # the `dev_gate_repeat_max` default: a red dev gate run repeats no more than this many times
GATE_SLOTS_DEFAULT = 3  # the `gate_slots` default: gate commands running at once on this host; 0 = no cap
GATE_HEAVY_SLOTS_DEFAULT = 1  # the `gate_heavy_slots` default: heavy gate commands running at once on this host (gate_slots.held heavy_n)
GATE_ARTIFACT_GLOBS_DEFAULT = [
    "test-results/**",
    "playwright-report/**",
    "screenshots/**",
    "page-dumps/**",
    "logs/**",
]  # the `gate_artifact_globs` default: worktree-relative globs of the screenshot, page-dump and log folders a red task gate keeps (gate_artifacts.py)
GATE_ARTIFACT_MAX_FILES = 200  # most files one red task gate run keeps as artifacts (gate_artifacts.py)
GATE_ARTIFACT_MAX_BYTES = 50 * 1024 * 1024  # most bytes one red task gate run keeps as artifacts (gate_artifacts.py)
GATE_ARTIFACT_MAX_VISITED = 10000  # most folder entries one artifact glob's walk lists in a worktree (gate_artifacts.py)
GATE_ARTIFACT_MTIME_SLACK_S = 0.05  # seconds a file mtime may lag the gate start (coarse kernel clock)
GATE_ARTIFACT_GLOBS_KEY = "gate_artifact_globs"  # the PROJECT_DEFAULTS key below
GATE_ARTIFACT_KEEP_DEFAULT = 5  # the `gate_artifact_keep` default: run folders kept per task, the newest ones (gate_artifacts.py)
GATE_ARTIFACT_KEEP_KEY = "gate_artifact_keep"  # the PROJECT_DEFAULTS key below
GATE_SLOT_POLL_S = 0.2  # seconds a gate waits between two tries for a free slot (gate_slots.py)
GATE_SLOT_DIR = "cs-gate-slots"  # the folder under the system temp dir that holds the slot files of gate_slots.py
PR_GATE_TAIL_LINES_DEFAULT = 20  # the `pr_gate_tail_lines` default: last lines of each red pr-ready gate run the Blocked text names
PR_FAILED_NAMES_DEFAULT = 10  # the `pr_failed_names` default: failed test names a red CI run names to the fixer (from its log); 0 = none
FIXER_ENABLED_DEFAULT = True  # the `fixer` setting's `enabled` default: the fixer session runs on a paused driver's open asks
FIXER_MAX_RUNS_DEFAULT = 2  # the `fixer` setting's `max_runs` default: fixer sessions per open ask before the lead is asked
FIXER_MAX_RESTARTS_DEFAULT = (
    2  # the `fixer` setting's `max_restarts` default: relaunches of a crashed driver before the run stops blocked; a lead retry resets the count
)
FIXER_MAX_EXTRA_DEFAULT = 1  # the `fixer` setting's `max_extra_attempts` default: fixer sessions with another approach after a failed or needs-lead run, per block since the newest lead retry; 0 = none
SMALL_BATCH_AUDIT_MAX_TASKS = 4  # `small_batch_audit_max_tasks` default: a stage with at most this many counted tasks (fix-plan tasks not counted) gets one combined arch audit instead of audit-sec and audit-arch; 0 = off
PROJECT_DEFAULTS: dict = {
    "auditor_max_turns": AUDITOR_MAX_TURNS,  # see above
    "auditor_escalate_max_turns": AUDITOR_ESCALATE_MAX_TURNS,  # see above
    "auditor_max_list_files": AUDITOR_MAX_LIST_FILES,  # see above
    AUDITOR_DIFF_PART_KEY: AUDITOR_DIFF_PART_CHARS,  # see above
    AUDITOR_DIFF_MAX_KEY: AUDITOR_DIFF_MAX_CHARS,  # see above
    "auditor_remit": AUDITOR_REMIT,  # role -> remit topics; see above
    "sec_audit_paths": SEC_AUDIT_PATHS,  # see above; a project list replaces it
    "small_batch_audit_max_tasks": SMALL_BATCH_AUDIT_MAX_TASKS,  # see above; a project value replaces it, 0 = off
    "repo": None,  # repo folder below the workspace; None = autodetect the one that holds AUDIT.md
    "repos": None,  # all repo folders below the workspace for the phase digest (git diff --stat each); None = just `repo`
    "test_command_hint": None,  # the project's real test command, e.g. a wrapper that sets up the environment; a task `Test:` line that runs bare pytest/python -m pytest gets a `testcmd:` error naming it; None = take the first `gates` command that runs pytest behind a wrapper
    "test_ban": [],  # list of {"pattern": regex, "use": text}: a task `Test:` command part matching a pattern is a plan error naming `use`; a malformed entry is ignored
    "scope_allow": [
        "tests",
        "docs",
        "notes",
    ],  # kinds of outside file that are no finding: tests (path holds a predicted file's name stem), docs (under docs_dir, or .md), notes (.notes/); [] = every outside file counts
    "generated_marker": GENERATED_MARKER_RE,  # regex; a tracked file whose first 5 lines match is a generated file: `plan check` warns when one is in Predicted paths, the scope guard allows it when a predicted source changed
    "audit_file": "AUDIT.md",
    "nested_repo_excludes": [],  # globs (repo-relative) written to every nested git repo's .git/info/exclude and .gitignore by prepare-repo, e.g. ["materials/", "sources/*/pages/"]; [] = none
    "nested_repo_dir_prefix": "",  # prefix (ends with "/") of the dirs that are nested repos a job worktree cannot hold, e.g. "workspace/"; a Predicted path or Test text naming one is a plan problem (only a lead step, `owner: ops`, may name it) and a task naming one without a git repo stops; "" = rule off
    "webtest_tools_available": True,  # false where headless sessions get no browser MCP tools: the final browser check is then recorded as `UNVERIFIED-WEB: skipped: no browser tools` (visible in its report, the retro digest and the PR body) and does not block the stage
    WEB_CHECK_SKIP_KEY: list(
        GATE_SKIP_PATHS
    ),  # changed-file globs a commit after the web check may touch (docs only) and keep its report current; [] = any change makes it stale
    "webtest_requires_tools": ["mcp__chrome-devtools"],  # tool-name prefixes the browser check needs; [] = never skip it
    UI_SHOTS_CMD_KEY: None,  # see UI_SHOTS_CMD_KEY above
    UI_SHOTS_DIR_KEY: None,  # see UI_SHOTS_DIR_KEY above
    "webtest_build": None,  # optional build command: the web-tester runs it first on the stage branch checkout and serves only that fresh build, naming the commit in its report; None = brief unchanged
    "docs_dir": "docs",  # folder below the repo that prepare-repo names in a `## Docs` section of CLAUDE.md (written only when the folder exists)
    "docs_links_cmd": "scripts/dev.sh links",  # command the final-docs writer runs to find and fix links a refactor broke; "" = no links step in the docs brief
    # docs freshness audit (freshness-auditor, Haiku): once per feature, in its finish phase, beside sec and arch; false = no audit
    "docs_fresh_audit": True,
    "empty_test_gate": True,  # empty-test check (pipeline/empty_tests.py, after the docs impact check): a changed test function with no assert, raises check or mock assertion is FAIL; false = off
    "empty_test_marker": EMPTY_TEST_MARKER_DEFAULT,  # comment on the def line or the line above that skips a test with no assertion; it must give a reason after the colon
    "empty_test_file_re": EMPTY_TEST_FILE_RE,  # regex over the repo path: the changed files the empty-test check reads as test files
    "manual_review_docs": [],  # doc paths (repo-relative) the acceptance reviewer reads with the diff to judge each `eyes:` item; [] = none listed
    "manual_review_retries": 1,  # extra reviewer calls, each for the `eyes:` items the previous reply left without a MANUAL line; 0 = none
    "acceptance_prep": [],  # setup commands (npm ci, a venv, a build) the acceptance step runs first in its fresh worktree, before the checklist commands; a failing one fails the step
    "worktree_setup": [],  # commands (venv, npm ci) run with sh -c in each NEW job worktree right after it is created, so a dev starts with a ready environment; a failing one removes the worktree and stops task creation; [] = none
    "worktree_setup_timeout": 900,  # seconds one worktree_setup command may run
    "worktree_requirements": [],  # repo-relative pip requirements globs (e.g. requirements*.txt) installed with `python -m pip install -r` into each NEW job worktree's venv after worktree_setup; a missing file is skipped; [] = none
    "worktree_venv_python": ".venv/bin/python",  # repo-relative python of the job worktree's venv (made by worktree_setup); the worktree_requirements installs run with it; a missing one fails the setup
    "reviewer_env": [],  # env var names the reviewer session gets (from os.environ, else test_env): a list of names, or REVIEWER_ENV_GATE = the whole test_env of the gates; [] = none
    "test_roots": [],  # repo-relative test folders (tasks 3, 4 read them); [] = none
    "test_wrap": [],  # test wrapper command parts (tasks 3, 4 read them); [] = none
    "roadmap_file": "",  # repo-relative roadmap file (task 13 reads it); "" = none
    "seed_build": [],  # repo-relative build outputs copied (mtime kept) from the main checkout into each new worktree, so tests work before the first build; [] = none
    "branch_work": "stage/{feature}",  # tasks are merged and tested here; {feature} = feature (or stage) name; a fixed name wins
    "branch_release": None,  # the lead merges work -> release; only release is pushed. None = detected per repo (release_branch); project() fills the main repo's
    "changelog_file": "CHANGELOG.md",  # repo-relative changelog whose added lines the PR body lists as user-visible effects (pr_body.py)
    "test_env": {},  # env vars the test commands need, e.g. {"SOME_ROOT": "."}
    "regenerate_after_merge": [],  # rows [{"cmd", "paths"}]: after a wave merge each cmd runs once in the repo; only changes under its paths are committed; [] = nothing runs (merge_regen.py)
    "pin_manifest": "Cargo.toml",  # manifest file name whose `path =` dependency pins version-bump rewrites to the new version when the target crate uses `version.workspace`; empty = off
    "release_script": None,  # repo-relative script run by version-bump and release: `current [REF]` prints X.Y.Z, `set OLD NEW ENTRY` edits the version files and prints them; None = no release steps
    "release": None,  # opt-in release section {"version_files": [{"path", "pattern", "count"}], "tag_pattern", "types": {commit type: patch|minor|major}, "extra_workflow"}: a release after the squash-merge; None = no release (see release_entries)
    "quality_tools": None,  # {".ext": ["tool", ...]} for the advisory quality run (audit/qualityrun.py); None = QUALITY_TOOLS. Python/C++ tools run only when listed here, e.g. {".py": ["ruff", "mypy"], ".cpp": ["clang-tidy", "cppcheck"]}
    "prereview_skip": PREREVIEW_SKIP_REVIEWER,  # a skipped local pre-review (diff too big, no diff, server problem): "reviewer" = the paid reviewer reviews, the skip is logged; "ask_main" = the lead decides
    "max_tasks": 30,  # the task-limit rule (plan_limit_rule.limit_rule_text): a phase may plan at most this many tasks not yet started; more work goes into phases (Plan.md) or a second stage. Tasks that have started and fix tasks of a fix round do not count
    "phase_size": 20,  # the task-limit rule (plan_limit_rule.limit_rule_text): a stage outside a phases/ folder may plan at most this many tasks not yet started (plan check); above it the plan goes into phases. max_tasks still applies to it
    "gate_flake_rerun": True,  # a task gate run that is red reruns its red commands once, unchanged, in the job worktree; a command green on the rerun is a flake, not the task's failure (the report names it `base-flake: <test ids>`); False = every red counts
    "gate_collision_reruns": 1,  # a red task gate whose output names one test file reruns that file alone this many times; green on a rerun is a collision, not the task's failure
    "gate_base_check": True,  # a task gate run that is red also runs its red commands on the stage base (the main checkout); a command red there too is not counted against the task (the report names it); False = every red counts
    "gate_reuse": True,  # a gate or job check already green on the identical tree is not rerun; false always reruns (database state)
    "gate_artifact_globs": GATE_ARTIFACT_GLOBS_DEFAULT,  # worktree-relative globs of files a red task gate run keeps (gate_artifacts.py): screenshots, page dumps, logs modified during the run; [] = keep none
    "gate_artifact_keep": GATE_ARTIFACT_KEEP_DEFAULT,  # run folders of one task a red task gate run keeps as artifacts, the newest ones (gate_artifacts.py); older ones are removed
    "gate_watch": [],  # folders below the main checkout (e.g. ["workspace/progress"]) a task gate must not change: the gate report warns, naming the changed paths and the tests that mention them; [] = off
    "preflight_gates": True,  # plan.py run / wave.py run / wave.py feature run the gates on the base first and refuse a red base; false = no check
    "preflight_solo_rerun": PREFLIGHT_SOLO_DEFAULT,  # command the red-base preflight runs once with only its failed test ids ({ids} = shell-quoted ids): a id green there is a load flake, red there a real red; "" = no rerun
    "serve_commands": [],  # extra command prefixes servectl may start (the project's own dev server), e.g. ["npm run serve"]; the loopback static server is always allowed (SERVE_DEFAULT_COMMANDS). A prefix ending in <port> takes exactly one port word
    "publish": {},  # {artifact_url: {"cwd": dir below the project, "build": one command, "page": file below cwd, "files": {published_path: file below cwd}}}: the republish step rebuilds the page and publishes it in place; see publish_entries
    "missing_binaries": [
        "ffmpeg",
        "ffprobe",
    ],  # binaries a red-base failure names when its output has MISSING_BINARY_MARK (the red-base message adds a line listing them)
    "tool_settings": {},  # {key: value} overriding a named tool setting (configuration/literals.py `tool_setting`); env CS_<NAME> wins over it
    "acceptance_timing_flag": None,  # flag appended to the project test command in the acceptance command lines (timing output goes to the stage reports folder); None = no flag
    "pipeline_install_check": None,  # command the driver runs after each phase merge, before the next phase; a failure blocks the stage; None = no check
    "testrun_sync_cmd": None,  # command the plan testrun runs once in its fresh checkout when a Test line exits 127 (its runner is missing), then runs that line again; None = no sync, the line only gets a `setup:` note
    "pipeline_install_sync": None,  # command the driver runs when pipeline_install_check fails, then the check again ({work_branch} as in the check); still failing or a failed sync blocks; None = no sync
    "ci_available": True,  # false where no CI runs for the repo: pr-ready and master-merged skip the CI waits and merge on green local gates, and say so
    "wiring_dirs": [],  # repo folders whose new source files must be imported by another tracked file (orphan check, plan_wiring_orphans.py); [] = no check
    "e2e_globs": [],  # globs of Predicted paths that make a task end-to-end (plan_e2e.py); [] = no check
    "e2e_harness": [],  # repo files of the end-to-end harness (plan_e2e.py); [] = no harness check
    "gate_time_warn_s": GATE_TIME_WARN_DEFAULT,  # seconds per gate kind {"unit", "merge", "full"} above which a gate run is slow
    "gate_time_growth": GATE_TIME_GROWTH_DEFAULT,  # {"baseline_s": {gate name: seconds}, "max_pct": percent}: a gate over its baseline by more than max_pct is flagged; empty baseline_s = no check
    "merge_only_tests": MERGE_ONLY_TESTS_DEFAULT,  # test files run only by the merge gate (gates_merge), never by a task's Test line or the unit gates
    "db_fixture_notice": DB_FIXTURE_NOTICE_DEFAULT,  # ptest's notice line for test functions that take the db fixture and that ptest does not run
    "dev_gate_full_cmds": DEV_GATE_FULL_CMDS_DEFAULT,  # commands the dev gate runs in full (dev_gate_audit); [] = none
    "dev_gate_repeat_max": DEV_GATE_REPEAT_MAX_DEFAULT,  # most times the dev gate repeats a red run; 1 = no repeat
    "affected_test_cmd": None,  # command that runs the task's `Affected tests:` files after its Test lines ({files} = the file names, space separated); None = the step does not run
    # repo-relative source root of the project: its `tests` dir is scanned for the related tests of a changed file (affected.py --root);
    # the default is this pipeline's own package
    "affected_source_root": AFFECTED_SOURCE_ROOT,
    "source_guard_tests": [],  # test files that scan the test tree (source guards); run through affected_test_cmd when the task diff changes a test file; [] = none
    "dev_format_cmd": None,  # command that formats the files a dev changed (named in the dev brief); None = no formatting step
    "job_check_cmd": None,  # command that checks the job worktree after a dev report (worktree_check.py); a red exit sends the dev back with its output tail; None = off
    "pr_gate_tail_lines": PR_GATE_TAIL_LINES_DEFAULT,  # last lines of each output (first run, retry) a red pr-ready gate names in its Blocked text; 0 = no tail
    "pr_failed_names": PR_FAILED_NAMES_DEFAULT,  # failed test names a red pr-ready CI run names from its failed log (`gh run view --log-failed`); 0 = none; needs pr_gate_tail_lines above 0
    "gate_slots": GATE_SLOTS_DEFAULT,  # gate commands that may run at once across every driver on this host (gate_slots.py); 0 = no cap. Caps the load so a step's gate runs fit the 540 s budget
    "gate_heavy_slots": GATE_HEAVY_SLOTS_DEFAULT,  # heavy gate commands that may run at once on this host (gate_slots.py heavy_n); 0 = no heavy cap
    "gate_heavy": False,  # true = the stage declares every gate heavy, so each gate takes a heavy slot first
    "launcher": "",  # the repo's launcher command (e.g. "python3 -I scripts/pipeline_auto.py"); "" = no guard. A bare `cs-wave run` is refused unless the auto permission flags are set (launcher_guard.py)
    "checks_optional": [],  # CI check run names a red result of which does not block pr-ready (e.g. ["codecov/patch"]); [] = every check run blocks
    "findings_fix_rounds": 2,  # most fix rounds one pr-ready FAIL on code-scanning findings may start before the task is BLOCKED
    "home_guard_paths": HOME_GUARD_PATHS_DEFAULT,  # paths below $HOME that ptest hashes before and after a run (a changed one fails the run); a missing path hashes as absent
    "home_guard_ignore": HOME_GUARD_IGNORE_DEFAULT,  # globs of home files ptest leaves out of the home hash (session-written state)
    "home_guard_relink": HOME_GUARD_RELINK_DEFAULT,  # launcher path below $HOME -> glob of link targets an updater may relink it to; a project setting replaces it
    BACKLOG_LOOP_KEY: BACKLOG_LOOP_DEFAULT,  # the unattended backlog.md loop settings: {"sender", "replans", "retry_sessions", "resume_max"}; a project value replaces the whole object
    "fixer": {
        "enabled": FIXER_ENABLED_DEFAULT,
        "max_runs": FIXER_MAX_RUNS_DEFAULT,
        "max_restarts": FIXER_MAX_RESTARTS_DEFAULT,
        "max_extra_attempts": FIXER_MAX_EXTRA_DEFAULT,
    },  # {"enabled": bool, "max_runs": int, "max_restarts": int, "max_extra_attempts": int}: the fixer pause hook; enabled false = the driver exits blocked as before; max_runs = fixer sessions per open ask; max_restarts = relaunches of a crashed driver; max_extra_attempts = sessions with another approach after a failed or needs-lead run
}
FIXER_KEY = "fixer"  # the PROJECT_DEFAULTS key above
FIXER_ENABLED_KEY = "enabled"  # the `fixer` setting's key: false switches the pause hook off
FIXER_MAX_RUNS_KEY = "max_runs"  # the `fixer` setting's key: fixer sessions per open ask
FIXER_MAX_RESTARTS_KEY = "max_restarts"  # the `fixer` setting's key: relaunches of a crashed driver per run
FIXER_MAX_EXTRA_KEY = "max_extra_attempts"  # the `fixer` setting's key: fixer sessions with another approach after a failed or needs-lead run
GATE_FLAKE_RERUN_KEY = "gate_flake_rerun"  # the PROJECT_DEFAULTS key above
GATE_BASE_CHECK_KEY = "gate_base_check"  # the PROJECT_DEFAULTS key above
GATE_REUSE_KEY = "gate_reuse"  # the PROJECT_DEFAULTS key above
GATE_COLLISION_RERUNS_KEY = "gate_collision_reruns"  # the PROJECT_DEFAULTS key above
GATE_TIME_WARN_KEY = "gate_time_warn_s"  # the PROJECT_DEFAULTS key above: seconds per gate kind before a gate run is noted as slow
GATE_TIME_GROWTH_KEY = "gate_time_growth"  # the PROJECT_DEFAULTS key above: per-gate baseline seconds and the most growth over it
MERGE_ONLY_TESTS_KEY = "merge_only_tests"  # the PROJECT_DEFAULTS key above: test files only the merge gate runs
DB_FIXTURE_NOTICE_KEY = "db_fixture_notice"  # the PROJECT_DEFAULTS key above: ptest's notice line for db-fixture tests
DEV_GATE_FULL_CMDS_KEY = "dev_gate_full_cmds"  # the PROJECT_DEFAULTS key above: the dev gate's full commands
DEV_GATE_REPEAT_MAX_KEY = "dev_gate_repeat_max"  # the PROJECT_DEFAULTS key above: most repeats of a red dev gate run
AFFECTED_TEST_CMD_KEY = "affected_test_cmd"  # the PROJECT_DEFAULTS key above: the runner of the Affected tests (testrun.py)
AFFECTED_SOURCE_ROOT_KEY = "affected_source_root"  # the PROJECT_DEFAULTS key above: the source root whose tests dir the related-tests check scans
SOURCE_GUARD_TESTS_KEY = "source_guard_tests"  # the PROJECT_DEFAULTS key above: source guard test files (gate_source_guards.py)
DEV_FORMAT_CMD_KEY = "dev_format_cmd"  # the PROJECT_DEFAULTS key above: the formatter the dev brief names for changed files
JOB_CHECK_CMD_KEY = "job_check_cmd"  # the PROJECT_DEFAULTS key above: the check run in the job worktree after a dev report (worktree_check.py)
JOB_CHECK_TAIL_LINES = 40  # output lines a red job check names in its FAIL verdict (the tail of its output)
DOCS_LINKS_CMD_KEY = "docs_links_cmd"  # the PROJECT_DEFAULTS key above: the links command the final-docs brief names
DOCS_LINKS_FALLBACK = (
    f"{PIPELINE_SRC_DIR}/tools/docs_links.py"  # stdlib link checker (python3 -I, FILE args): named by prepare-repo when docs_links_cmd is not runnable
)
GATE_SLOTS_KEY = "gate_slots"  # the PROJECT_DEFAULTS key above: gate commands running at once on this host
GATE_HEAVY_SLOTS_KEY = "gate_heavy_slots"  # the PROJECT_DEFAULTS key above: heavy gate commands running at once on this host
GATE_HEAVY_KEY = "gate_heavy"  # the PROJECT_DEFAULTS key above: true = the stage declares every gate heavy
PR_GATE_TAIL_LINES_KEY = "pr_gate_tail_lines"  # the PROJECT_DEFAULTS key above: tail lines a red pr-ready gate names
PR_FAILED_NAMES_KEY = "pr_failed_names"  # the PROJECT_DEFAULTS key above: failed test names a red pr-ready CI run names
TEST_ENV_KEY = "test_env"  # the PROJECT_DEFAULTS key above: env vars the test commands need; the gate-run record keys on them
REGENERATE_KEY = "regenerate_after_merge"  # the PROJECT_DEFAULTS key above: generated files a wave merge regenerates and commits
LAUNCHER_KEY = "launcher"  # the PROJECT_DEFAULTS key above: the repo's launcher command (launcher_guard.py)
PREFLIGHT_KEY = "preflight_gates"  # the PROJECT_DEFAULTS key above
PREFLIGHT_SOLO_KEY = "preflight_solo_rerun"  # the PROJECT_DEFAULTS key above
EMPTY_TEST_KEY = "empty_test_gate"  # the PROJECT_DEFAULTS key (empty_tests.py gate switch)
EMPTY_TEST_DEFAULT = True  # the key when pipeline.json does not set it
EMPTY_TEST_MARKER_KEY = "empty_test_marker"  # the PROJECT_DEFAULTS key
EMPTY_TEST_FILE_KEY = "empty_test_file_re"  # the PROJECT_DEFAULTS key
SECRET_SCAN_CONFIG_KEY = "secret_scan_config"  # noqa: S105  # a JSON key name, not a secret  # nosec B105 - a JSON key name, not a secret; pipeline.json key, not a PROJECT_DEFAULTS key: a gitleaks config path (relative to the repo); unset = gitleaks' own rules
GITLEAKS_TOOL = "gitleaks"  # the secret scanner binary (gate_secrets.scan_diff)
GITLEAKS_CLEAN_RC = 0  # gitleaks exit code: no leak found
GITLEAKS_LEAKS_RC = 1  # gitleaks exit code: at least one leak found
SECRET_SCAN_TIMEOUT_S = 120  # seconds for one gitleaks run over the task diff
WIRING_DIRS_KEY = "wiring_dirs"  # the PROJECT_DEFAULTS key: repo folders the orphan check covers
WIRING_SOURCE_EXTS = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")  # source files the orphan check reads and checks
WIRING_PY_EXT = ".py"  # the Python source extension: its import lines name dotted modules, not quoted paths
WIRING_ALIAS_PREFIXES = ("@/",)  # JS/TS path-alias prefixes of an import specifier: the rest is a repo path
WIRING_TEST_RE = r"(^|/)(test_[^/]*|[^/]*\.(test|spec)\.[^/]+)$|(^|/)tests?/"  # regex: a test file, never an orphan
WIRING_IMPORT_LINE_RE = r"^\s*(?:\}\s*)?(?:from\s|import\b|export\b.*\bfrom\b|(?:const|let|var)\s.*\brequire\s*\(|require\s*\(|(?:await\s+)?import\s*\()"  # regex: a line that starts an import (a comment or a string never does)
WIRING_QUOTED_RE = r"""['"]([^'"]+)['"]"""  # regex: the module specifier of a JS/TS import line
WIRING_PY_FROM_RE = r"^\s*from\s+([\w.]+)\s+import\s+(.+)$"  # regex: a Python `from X import Y` line
WIRING_PY_IMPORT_RE = r"^\s*import\s+([\w.]+)"  # regex: a Python `import X` line
WIRING_SPLIT_RE = r"[^\w-]+"  # regex: splits a module specifier into the names it is made of
KNIP_CONFIG_FILE = "knip.json"  # the knip config at the repo root; its `entry` globs are never orphans
KNIP_ENTRY_KEY = "entry"  # the knip.json key that lists the entry files
WIRING_ORPHAN_LINE = "- orphan: {}"  # one line of the orphan report per orphan file
WIRING_NONE_TEXT = "No orphans: every new file under wiring_dirs has an importer.\n"  # the report text when no orphan is found
