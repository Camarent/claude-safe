"""Plan and task rules: task size caps, per-file task phrases, dry-run fields and extension lists."""

import re
from typing import NamedTuple

from .layout import REUSE_OPT, WORK_DIR
from .limits import EV_DISPATCH, EV_SKIP
from .paths import QRUN_WRAPPER
from .pipeline_src import PIPELINE_SRC_DIR

NO_TASKS_HINT = "cs-wave feature --feature {stage}"  # `cs-wave run` on a stage that has Plan.md and no TASKS.md: the command that plans its phases instead
STARTED_EVENTS = (EV_DISPATCH, EV_SKIP)  # orch.jsonl events that mark a task as started (plan.py task --before never renumbers or delays such a task)
TASK_FILES_FAIL = 8  # above this plan_check fails: split the task by seam
MAX_TEST_REF_FILES = 3  # the mentions rule (check_test_refs) skips a symbol found in more test files than this as generic; 0 turns that skip off
AFFECTED_RUN_MAX = 100  # a dev brief tells the dev to run up to this many Affected tests in one cs-qrun call; a longer list runs its first N then, the rest at the gate; testrun.py runs the same first N after the Test lines
# a runner argv with one of these words (by basename) followed by a short-option cluster holding c (-c, -lc, -xc, -ec) runs a shell string: testrun never uses it as a test runner
SHELL_RUNNER_WORDS = ("bash", "sh", "zsh", "dash", "ksh")
SHELL_COMMAND_FLAG_RE = r"-[A-Za-z]*c[A-Za-z]*"  # the argv word that makes a shell word take its command string
AFFECTED_SKIP_FILE = "conftest.py"  # a test support file, never a test: the Affected run must not hand it to the test runner
OPEN_ASK_NOTICE = "cs-plan: the driver has an open ask on {asks}; the new task waits for the lead to answer it"  # cs-plan task on a stage with an open driver ask: one stderr line naming the ask ids
PLAN_REVIEW_SKIPPED_NOTICE = f"plan review did not run: fix the plan problems above, then run cs-plan run again with {REUSE_OPT}"  # cs-plan run stopped on a plan problem before the review
AFFECTED_SKIP_DIRS = frozenset({".git", ".wt", ".venv", ".uv", "node_modules"})  # trees the Affected run does not search for a bare test file name
REPO_PATH_SEP = "/"  # the separator of a repo path: a test-file argument with it is a path, not a bare name (testrun._runner_prefix, _changed_test_files)
AFFECTED_TEST_NAME_RE = r"(?:test_[^/]+|[^/]+_test|[^/]+\.(?:test|spec))\.\w+"  # the basename of a test file: test_*.<ext>, *_test.<ext>, *.test.<ext>, *.spec.<ext> (conftest.py and helpers fail); affected.py repeats it, it runs without the pipeline package
AFFECTED_NOT_TEST_PATHS = frozenset(
    {PIPELINE_SRC_DIR + "/tools/pipeline/phases_test.py"}
)  # source modules whose basename matches AFFECTED_TEST_NAME_RE but that hold no tests (the phase-test module): testrun._changed_test_files never hands them to the runner
RESEARCH_ROWS_PREFIX = (
    "research-rows:"  # warning prefix of brieflint._research_rows_problems: a Type: research brief whose Done says 'one row per X' with a turn cap this low
)
RESEARCH_TYPE_RE = r"(?im)^\W*type:\s*research\b"  # the brief line that makes a task a research task (brieflint._research_rows_problems)
RESEARCH_ROWS_DONE_RE = r"(?im)^\W*done(?: when)?\s*:[^\n]*\bone row per\b"  # a Done line that asks one table row per item (brieflint._research_rows_problems)
RESEARCH_ROWS_TURN_CAP = 25  # a research brief with one-row-per Done and turns at or below this gets the research-rows warning
JQ_FILE_MAX_BYTES = 1_000_000  # brieflint reads a json file for its jq key check only up to this size
REPORT_TASK_TYPE = "report"  # the Type: of a task whose dev writes a report into its Outputs files: only it gets ENV_OUTPUT_FILES (driver.output_env)
GIT_ENTRY = ".git"  # a dir holding this entry (dir or file) is a git repo root: graph_merge_steps._has_job_branches
PER_FILE_PHRASES = (  # heuristic: a task whose Goal/Done text matches one of these regexes decides something file by file (plan_rules.per_file_problems)
    r"(?i)\bfor (?:each|every) (?:[\w./*-]+ ){0,2}(?:file|module|page|entry|record)s?\b",
    r"(?i)\b(?:decide|decision)s? (?:\w+ )?per[- ](?:file|module|page|entry)\b",
    r"(?i)\bper[- ]file\b",
    r"(?i)\beach (?:\w+ )?file in\b",
    r"(?i)\b(?:every|all) files? (?:in|under|of|matching)\b",
)
PER_FILE_CHECK_PHRASES = (
    "undecided",
    "every file",
    "each file",
    "all files",
    "for f in",
    "xargs",
    "find ",
)  # a `Test:` line holding one of these counts as a per-file machine check
OUTPUTS_FIELD = "Outputs"  # task line `Outputs: a, b`: one expected file or count per input of a per-file task
TOOL_FIELD = "Tool"  # task line `Tool: path args`: a script the task runs over data
DRYRUN_FIELD = "Dry run"  # task line `Dry run: <cmd>  # expect > N changes`
DRYRUN_FLAGS = ("--dry-run", "--dry", "--check", "--preview")  # a script Predicted path used with one of these needs a `Dry run:` line
SCRIPT_EXTS = (".js", ".mjs", ".cjs", ".py", ".sh")
DRYRUN_COUNT_RE = r"(?i)\b(\d+)\s+(?:changes?|changed|updates?|updated|records?|files?|matches|matched|rewrites?|rewritten)\b"  # first hit in the dry-run output is the effect count
DRYRUN_TIMEOUT_S = 120  # one `Dry run:` command in the temp worktree
DRYRUN_SHELL = ("sh", "-c")
SYNTAX_CHECK_SHELL = ("bash", "-n", "-c")  # parses a done_when or Test command without running it (plan_shell_syntax)
SYNTAX_TIMEOUT_S = 10  # one `bash -n` parse of a done_when or Test command
TESTRUN_MISSING_RUNNER_EXIT = (
    127  # shell "command not found": a Test line's runner is missing in a fresh checkout, a setup problem and not a plan error (plan_testrun.testrun_stage)
)
TESTRUN_SYNC_SETTING = "testrun_sync_cmd"  # project setting: the command testrun runs once in its fresh checkout when a Test line exits TESTRUN_MISSING_RUNNER_EXIT, then runs the line again


class SetupFailurePatterns(NamedTuple):
    """Output patterns of a Test line that died on its setup: group 1 of `module` is the missing dotted module, of `file` the missing file path (plan_testrun.setup_problem)."""

    module: re.Pattern[str]
    file: re.Pattern[str]


SETUP_FAILURE = SetupFailurePatterns(
    module=re.compile(r"No module named '([\w.]+)'"),  # import and collection errors
    file=re.compile(r"No such file or directory: '([^']+)'"),  # a config or data file the line reads
)
TASK_DIR_WEIGHT = 5  # a Predicted directory or glob entry counts as this many files for the size cap
DONE_WHEN_EXTS = frozenset(  # a bare name (no `/`) in `done_when` is taken as a file only with one of these extensions
    (
        "py",
        "js",
        "mjs",
        "cjs",
        "ts",
        "tsx",
        "jsx",
        "json",
        "md",
        "txt",
        "yaml",
        "yml",
        "toml",
        "sh",
        "rs",
        "go",
        "html",
        "css",
        "csv",
        "log",
        "xml",
        "ini",
        "cfg",
        "lock",
        "sql",
    )
)
CMD_WRAPPERS = (
    QRUN_WRAPPER,
    "qrun.py",
    "python3",
    "python",
    "node",
    "bash",
    "sh",
)  # command words put before the real executable of a done_when / Test / gate command; plan_commands strips them (matched by basename)
CMD_WRAPPER_OPTS = ("--", "-I", "-u", "-B")  # option words right after a wrapper (`cs-qrun --`, `python3 -I`); also stripped
CMD_OUTPUT_OPTS = ("-o", "--out", "--output")  # the word after one of these is an output file the command makes, not a checked path
CMD_BUILD_DIRS = ("target", "dist", "build", "out", "node_modules", ".uv")  # first path part of a file a build makes: never flagged as missing
CMD_SUGGEST_DEPTH = 3  # a bare argument may name a directory at most this many path parts deep (`did you mean`)
CMD_REF_TOOLS = ("git", "gh")  # version-control and forge CLIs: their arguments are refs, revisions or ids, never files; only the executable is checked
CMD_REF_MARKERS = ("..", "~", "^", "@{")  # an argument holding one of these is a revision (`HEAD~1`, `master..dev`, `HEAD^{tree}`), never a path
CMD_REF_PREFIX = "refs/"  # an argument starting with this is a full ref name (`refs/tags/v0.1.0`), never a path

SHARED_MIN = 3  # a file listed by this many tasks of one stage: `shared-file:` error for a data or registry file (plan_lint)
SHARED_WAVE_MIN = 2  # a file listed by this many tasks of one wave: `shared:` warning (plan_check); other waves do not count
REGISTRY_WORDS = frozenset(("ids", "lock", "registry", "edited", "list"))  # whole name tokens that mark an append-only registry file
TEST_NAME_RE = r"(?i)(?:^|[._-])(?:tests?|spec)(?:[._-]|$)"  # a test file name is never a registry
OPS_DOCS_PREFIX = "docs/"  # the tracked docs dir a lead-only ops record would land in (plan_check_ops_record)
OPS_RECORD_WORDS = (
    "observed",
    "observation",
    "manual check",
    "by hand",
    "spot check",
    "lead ran",
)  # title or Goal words that mark a lead's manual observation (plan_check_ops_record)
TEST_ENV_WORDS = (
    "chrome",
    "chromium",
    "puppeteer",
    "playwright",
    "--remote-debugging",
    "headless",
)  # a Test:/Done command with one of these needs a live browser
TEST_ENV_MAX_FILES = 5  # test files scanned per task for gitignored paths
TEST_ENV_MAX_BYTES = 200_000  # bytes read per scanned test file
# dirs the plan check never walks for test files: VCS, build and cache output, job worktrees (.wt), virtualenvs (.venv, .uv)
PLAN_TEST_SCAN_SKIP_DIRS = frozenset({".git", "node_modules", "target", WORK_DIR, "dist", "__pycache__", ".wt", ".venv", ".uv"})

NEG_GREP_RE = (
    r"(?:!\s*(?:\w+\s+)?grep\b|\bgrep\s+-\w*[Lv]\w*\b)"  # a negative grep in a Done/Test line: `! grep`, `grep -L`, `grep -vq` (plan_rules.check_negative_tag)
)
MARKUP_TAGS = (
    "script",
    "style",
    "div",
    "span",
    "a",
    "img",
    "link",
    "meta",
    "iframe",
    "form",
    "input",
    "button",
    "table",
    "body",
    "head",
    "html",
    "svg",
    "canvas",
    "video",
    "audio",
    "section",
    "nav",
    "ul",
    "li",
    "p",
)  # tags whose bare ban the `neg:` warning names (a generic `<word` is also code: `Vec<String`)
BARE_TAG_RE = (
    r"<(?:" + "|".join(MARKUP_TAGS) + r")\\?[\"']"
)  # a markup tag fragment that ends at the closing quote, escaped or not: `"<script"`, `\"<div\"` (no attribute, no `>`)
SUBPROCESS_GUARD_TEST = "test_subprocess_env_home"  # the test that keeps subprocess calls off the real HOME; a task adding a subprocess test names it in Done
SUBPROCESS_GUARD_PREFIX = "subprocess-env:"  # error prefix of plan_rules.subprocess_guard_problems; plan_check.errors_of fails on it
SUBPROCESS_TASK_RE = r"(?im)^(?:Test|Goal):.*\bsubprocess\b"  # a Test or Goal line that names subprocess
DONE_SECTION_RE = r"(?ms)^Done:(.*?)(?=^[A-Z][\w ]*:|\Z)"  # the Done section of a task file: up to the next Capitalised `Key:` line
WEBTEST_WARN_PREFIX = "webtest:"  # warning prefix of plan_rules.check_webtest_type; plan_check.errors_of never fails on it
PREREQ_WARN_PREFIX = "prereq:"  # warning prefix of plan_rules.check_unlisted_prereq; plan_check.errors_of never fails on it
DOCS_WAVE_PREFIX = "docs-wave:"  # error prefix of plan_rules.check_docs_wave (a docs task beside an undepended code task of its wave)
DOCS_WAVE_DIR = "docs/"  # a Predicted path under this folder is a docs path (plan_rules.check_docs_wave)
AFFECTED_WARN_PREFIX = "tests-use:"  # warning prefix of plan_rules.check_affected_tests; plan_check.errors_of never fails on it
SCOPE_ALLOW_ALL = (
    "tests",
    "docs",
    "notes",
)  # pipeline.json `scope_allow`: kinds of file outside the predicted paths that are no finding (tests: a test file whose path holds a predicted file's stem; docs: under `docs_dir` or a .md file; notes: under SCOPE_NOTES_DIR)
SCOPE_NOTES_DIR = ".notes"  # folder of project notes (kind `notes` of `scope_allow`)
SCOPE_STEM_MIN = 3  # a predicted file's name stem shorter than this ties no test file to it
SCOPE_TEST_RE = r"(?i)(?:^|[/._-])(?:tests?|spec)(?:[/._-]|$)"  # a test path
SCOPE_HINT_NOTE = " Predicted paths are a planning hint: a file outside them is never a FAIL by itself."  # reviewer brief, every review


class ScopePhrases(NamedTuple):
    """Regexes (case-insensitive) of plan_check_scope: `forbid` matches a Done line that bans touching tests; `ask` matches a Goal or Done line that asks to change them."""

    forbid: tuple[str, ...]
    ask: tuple[str, ...]


TEST_SCOPE = ScopePhrases(
    forbid=(
        r"\btests?\b[^.\n]{0,40}\b(?:untouchable|off[- ]limits|must not be (?:edited|touched|changed))",
        r"\bdo not (?:edit|touch|change|modify)\s+(?:the\s+)?tests?\b",
    ),
    ask=(
        r"\b(?:remove|delete|edit|rewrite|change|modify|update)\s+(?:the\s+|these\s+|existing\s+|old\s+)*(?:tests?|test_\w+|test files?|test-only functions?|test functions?)\b",
    ),
)  # a task whose Done bans test edits while another line asks for them is contradictory (plan_check_scope.check_done_scope)


class CleanupPhrases(NamedTuple):
    """Regexes (case-insensitive) of plan_check_scope.check_cleanup_test: `task` matches a title or Goal that makes a cleanup task; `dead_scan` matches the Test line that runs the dead-code scan."""

    task: tuple[str, ...]
    dead_scan: str


CLEANUP = CleanupPhrases(
    task=(r"\bclean[- ]?up\b", r"\bdead[- ]code\b", r"\bstale\b"),
    dead_scan=r"\bdead\b",
)  # a cleanup task needs the docs link check and a lead-verified dead-code scan in its Test lines (plan_check_scope.check_cleanup_test)
HEADLESS_GREP_NOTE = " Refused in headless runs: recursive search in bash (`grep -r`, `grep -rn`; name the files, or use the Grep tool for those)."  # dev brief, every dev run: same wording as vibe_prompt TOOL_NOTES 'Refused in bash'
TEST_BAN_KEY = "test_ban"  # pipeline.json: list of {"pattern": regex, "use": text}; a task `Test:` command part matching a pattern is an error naming `use` (plan_testcmd.check_test_ban)
TEST_BAN_PREFIX = "testban:"  # error prefix of plan_testcmd.check_test_ban
TEST_WRAP_KEY = "test_wrap"  # pipeline.json: list of {"match": regex, "require": text, "use": wrapper}; a task `Test:` line matching `match` must contain `require` (plan_testwrap.check_test_wrap)
TEST_WRAP_PREFIX = "testwrap:"  # error prefix of plan_testwrap.check_test_wrap
REQUIRED_CHECKS_KEY = (
    "required_checks"  # pipeline.json: list of CI check names the project requires; absent or empty = off (plan_required_checks.check_required_checks)
)
REQUIRED_CHECKS_WARN_PREFIX = "required-checks:"  # warning prefix of plan_required_checks.check_required_checks; plan_check.errors_of never fails on it
CI_WORKFLOW_RE = r"^\.github/workflows/[^/]+\.ya?ml$"  # a Predicted path matching this is a CI workflow file (plan_required_checks)
CI_MATRIX_RE = r"(?i)\bmatrix\b"  # a task text with this word changes a matrix value of a CI workflow (plan_required_checks)
CI_JOBS_KEY_RE = r"^jobs:\s*$"  # the top-level `jobs:` key of a CI workflow (plan_required_checks)
CI_JOB_ID_RE = r"^  ([A-Za-z0-9_.-]+):\s*$"  # a job id key under `jobs:` (two-space indent) (plan_required_checks)
CI_JOB_NAME_RE = r"^    name:\s*['\"]?(.*?)['\"]?\s*$"  # a job's display name key (four-space indent) (plan_required_checks)
CI_JOB_MATRIX_RE = r"^\s+matrix:\s*$"  # a job block with this line holds a matrix (plan_required_checks)
OPENAPI_PIN_KEY = "openapi_pin"  # pipeline.json: {"test": pin test file, "marker": text of the regenerating task}; absent or empty = off (project.openapi_pin)
OPENAPI_PIN_PREFIX = "openapi-pin:"  # error prefix of plan_openapi_pin.check_openapi_pin
OPENAPI_PIN_ROUTE_RE = r"(?i)\broutes?\b"  # a task file matching this adds an API route (plan_openapi_pin)
OPENAPI_PIN_DESELECT_RE = r"--deselect[=\s]+\S+"  # a Test: part with this deselect no longer runs the pin (plan_openapi_pin)
GATE_MODE_PREFIX = (
    "gatemode:"  # error prefix of plan_gatemode.check_gate_modes: a final gate runs a script in its full mode though the script header lists modes
)
QRUN_OP_PREFIX = "qrun-op:"  # error prefix of plan_testcmd.check_qrun_operator
QRUN_OPS = ("!", "&&", "||", "|", ";")  # a word right after `cs-qrun --` that is a shell operator: cs-qrun runs a program, not a shell (exit 127)
QRUN_OP_RE = r"\bcs-qrun\s+--\s+(\S+)"  # the first word after `cs-qrun --` in a Test: line (plan_testcmd.check_qrun_operator)
QRUN_GLOB_PREFIX = "qrun-glob:"  # error prefix of plan_testcmd.check_qrun_glob: a Test: line passes a glob or a bare test path to cs-qrun, which runs no shell
QRUN_GLOB_ARGS_RE = r"\bcs-qrun\s+--\s+(.*)"  # the words after `cs-qrun --` of one Test: command part (plan_testcmd.check_qrun_glob)
QRUN_GLOB_CHARS_RE = r"[*?\[]"  # a glob character in one argument word, quoted or not (plan_testcmd.check_qrun_glob)
QRUN_GLOB_PATH_RE = r"/|\.\w+['\"]?$|^[^'\"]+$"  # an argument word that gets the glob check: a slash, a file suffix (quoted or not), or an unquoted word (a bare glob such as `test_*`); a quoted word with no slash or suffix is not checked (plan_testcmd.check_qrun_glob)
QRUN_GLOB_TEST_SUFFIX = ".py"  # the suffix of a bare test file given as the cs-qrun program (plan_testcmd.check_qrun_glob)
QRUN_GLOB_SHELLS = ("bash", "sh")  # programs that expand globs themselves: a `-c` script under them is no glob error
QRUN_GLOB_DEV_SCRIPT = "scripts/dev.sh"  # the dev script expands its own test globs (ptest): no glob error under it
QRUN_GLOB_USE = "scripts/dev.sh pytest <paths>"  # the runner the qrun-glob error names (plan_testcmd.check_qrun_glob)
CHAIN_PREFIX = "test-chain:"  # error prefix of plan_testcmd.check_test_chain: a Test: line chains commands and one part is neither cs-qrun nor read-only
CHAIN_AND = "&&"  # the one chain separator the driver runs itself (testrun.and_parts): each part is its own command
SHELL_ESCAPE_RE = r"\\."  # a backslash and the char it escapes, outside quotes (one token for both chain and bare scans)
SHELL_QUOTE_RE = (
    r"'[^']*'|" + r'"(?:\\.|[^"\\])*"'
)  # quoted text: single quotes have no escape; in double quotes a backslash escapes the next char, so `\"` does not end the text
CHAIN_SPLIT_RE = (
    SHELL_ESCAPE_RE + "|" + SHELL_QUOTE_RE + r"|&&|\|\||;"
)  # quoted and escaped text match first, so a separator inside them is not a chain (testrun.and_parts)
BARE_OP_SCAN_RE = (
    SHELL_ESCAPE_RE + "|" + SHELL_QUOTE_RE + r"|&&|\|\||[|;&<>]"
)  # token scan of a Test: value: an escaped char or quoted text is skipped; `&&` only splits parts, the other operators are bad (plan_testcmd.bare_part)
TEST_COMMENT_PREFIX = (
    "test-comment:"  # error prefix of plan_testcmd.check_test_comment: a Test: line ends with a trailing ` #` comment the gate reads as an argument
)
TEST_COMMENT_RE = r"""'[^']*'|"[^"]*"|(\s#)"""  # quoted text matches first; group 1 is an unquoted whitespace-then-# (plan_testcmd.check_test_comment)
UNITTEST_PATH_PREFIX = (
    "unittest-path:"  # error prefix of plan_testcmd.check_unittest_path: a Test: line runs `python3 -m unittest <file>.py`, which skips the project runner
)
UNITTEST_PATH_RE = r"\bunittest\s+(?:-\S+\s+)*(\S+\.py)(?=\s|$)"  # the test file a `-m unittest` Test: part names (plan_testcmd.check_unittest_path)
UNITTEST_PATH_USE = "the project runner: scripts/dev.sh ptest {name}"  # the runner the unittest-path error names; {name} is the test file basename (plan_testcmd.check_unittest_path)
COV_TEST_PREFIX = "cov-test:"  # error prefix of plan_testcmd.check_cov_test: the task text asks for --cov but no Test: line runs scripts/dev.sh pytest
COV_TEST_RE = r"--cov(?:-xml)?\b"  # a coverage flag in the task text outside its Test: lines (plan_testcmd.check_cov_test)
COV_TEST_RUNNER_RE = r"\bscripts/dev\.sh\s+pytest\b"  # a Test: part that runs the project pytest wrapper, the only runner that takes the coverage flags (plan_testcmd.check_cov_test)
TOOLCMD_PREFIX = "toolcmd:"  # warning prefix of plan_toolcmd.check_toolcmd: a task changes a pipeline module that tool_cmd runs as a script, and no test of the task runs it so
TOOLCMD_SUBDIR = "pipeline/"  # the tools subfolder whose modules tool sources run through tool_cmd("pipeline/<name>.py") (plan_toolcmd)
TOOLCMD_RE = r"""\btool_cmd\(\s*["']pipeline/([\w.-]+\.py)["']\s*\)"""  # the module names a tool source passes to tool_cmd (plan_toolcmd.tool_cmd_modules)
TOOLCMD_SKIP_DIR = "tests"  # tool folder the tool_cmd scan skips: a test that runs a module is a test, not a caller of it
TOOLCMD_TEST_RE = r"(?:^|/)test_[\w.-]*\.py$"  # a Predicted path or Test: word that names a test file (plan_toolcmd.check_toolcmd)
TIMING_GUARD_PREFIX = "timing-guard:"  # error prefix of plan_testcmd.check_timing_guard: a Test: line names a test file with opt-in timing guards (TIMING_TESTS skips them by default)
TIMING_GUARD_RE = r"\btiming_sensitive\b|\bTIMING_TESTS\b"  # the opt-in skip marks of a test file (plan_testcmd.check_timing_guard)
ISOLATED_PYTEST_PREFIX = "isolated-pytest:"  # error prefix of plan_testcmd.check_isolated_pytest: a Test: line runs python -I -m pytest
ISOLATED_PYTEST_RE = (
    r"\bpython3?\s+-I\s+(?:-\S+\s+)*-m\s+pytest\b"  # python -I -m pytest: -I drops PYTHONPATH and the venv (plan_testcmd.check_isolated_pytest)
)
ISOLATED_PYTEST_USE = "scripts/dev.sh pytest"  # the runner the isolated-pytest error names (plan_testcmd.check_isolated_pytest)
GREP_CASE_PREFIX = (
    "grep-case:"  # warning prefix of plan_testcmd.check_grep_case: a Test: `grep -q` without -i reads an Outputs file a model wrote, whose case may differ
)
GATE_USAGE_PREFIX = (
    "gate-usage:"  # error prefix of plan_testcmd.check_gate_usage: a Test: line passes a file path to a gate script that takes none, or names no tier it takes
)
GREP_QUIET_OPTS = ("q", "--quiet", "--silent")  # grep options that make the exit code the only output (plan_testcmd.check_grep_case)
GREP_CASE_OPTS = ("i", "--ignore-case")  # grep options that match regardless of case (plan_testcmd.check_grep_case)
REGEX_ANCHOR_PREFIX = "regex-anchor:"  # error prefix of plan_regex_clause.check_regex_clause: a Test/Done grep regex over many paths has no anchor and no -F
REGEX_CLAUSE_RE = r"(?m)^(?:Test|Done):\s*(.*)$"  # the Test: and Done: lines whose grep commands plan_regex_clause scans
REGEX_ANCHOR_RE = r"\^|\\[b<>]|[\w./-]+\.\w+:\d+"  # a grep pattern is anchored by ^, a word boundary (\b, \<, \>) or a full path:line
REGEX_GREP_RECURSIVE_LONG = ("--recursive", "--dereference-recursive")  # grep options that search a whole tree
REGEX_GREP_RECURSIVE_LETTERS = "rR"  # short grep options (one dash, grouped allowed) that search a whole tree
REGEX_GREP_FIXED_LONG = "--fixed-strings"  # grep option: the pattern is text, not a regex
REGEX_GREP_FIXED_LETTER = "F"  # short grep option (one dash, grouped allowed): the pattern is text, not a regex
REGEX_GREP_VALUE_OPTS = ("-A", "-B", "-C", "-m")  # grep options whose value is the next word, not a path or pattern
TEST_ROOTS_KEY = "test_roots"  # pipeline.json: list of {"runner", "root"}: a test runner runs inside its root, so a Test: path must not repeat the root (plan_testroot.check_vitest_root)
TEST_ROOT_PREFIX = "testroot:"  # error prefix of plan_testroot.check_vitest_root
TEST_CONFIG_PREFIX = "test-config:"  # error prefix of plan_testroot.check_front_config: a front-end Test: line runs where its runner finds no config
FRONT_CONFIG_GLOBS = {  # runner -> basename globs of its config file, matched in one folder (plan_testroot._holds_config)
    "vitest": ("vitest.config.*", "vitest.workspace.*", "vite.config.*"),
    "jest": ("jest.config.*",),
}
FRONT_RUNNERS = tuple(FRONT_CONFIG_GLOBS)  # front-end test runners a Test: line may run, directly, through npx or through a package script (plan_testroot)
FRONT_PKG_CONFIG_KEYS = {"jest": "jest"}  # runner -> the package file key that holds its config (plan_testroot._holds_config)
FRONT_WRAPPERS = ("cs-qrun", "npx", "npm", "pnpm", "yarn", "exec", "dlx", "node", "env", "cross-env")  # words that may stand before a runner and still run it
FRONT_WRAPPER_VALUE_FLAGS = {  # wrapper -> its flags whose value is the next word; plan_testroot._command_words drops the flag and its value (`env -u NAME vitest`)
    "env": ("-u", "--unset", "-C", "--chdir"),
    "npx": ("-p", "--package"),
    "node": ("-r", "--require", "--import", "--loader"),
}
FRONT_TIMEOUT_WORD = "timeout"  # the wrapper whose options and DURATION stand before the command (plan_testroot._timeout_end)
FRONT_SHELLS = ("bash", "sh")  # shells whose `-c` string is a command: read like a package script (plan_testroot._shell_c_runner)
FRONT_SHELL_FLAG = "-c"  # the shell flag whose next word is the command string
FRONT_ASSIGN_RE = r"^\w+="  # an environment assignment before a command name
FRONT_TEST_FILE_RE = r"\.(test|spec)\.[cm]?[jt]sx?$|(^|/)__tests__/"  # a Test: word that names a test file, not a redirect target or an option value
FRONT_CONFIG_FLAG = "--config"  # the runner flag that names its config file; the hint of the test-config error
FRONT_CONFIG_FLAGS = (
    FRONT_CONFIG_FLAG,
    "-c",
    "--root",
    "--rootDir",
    "--dir",
    "--prefix",
)  # runner flags that pick the config or the folder: a Test: line with one is never test-config
FRONT_ENV_PREFIXES = ("VITEST_", "JEST_")  # an environment assignment with one of these name prefixes picks the runner's folder (plan_testroot)
FRONT_CD_WORD = "cd"  # a Test: line that changes folder first is not checked: its run folder is not the repo root (plan_testroot)
FRONT_PKG_MANAGERS = ("npm", "pnpm", "yarn")  # a Test: line that runs one of these runs the package script it names (plan_testroot)
FRONT_PKG_RUN_WORD = "run"  # the optional word between a package manager and its script name (`npm run test:web`)
FRONT_PKG_FILE = "package.json"  # the repo-root package file whose `scripts` table plan_testroot reads
FRONT_PKG_SCRIPTS_KEY = "scripts"  # the package.json key that maps a script name to its command text
OUTPUT_PATH_PREFIX = "outputs:"  # error prefix of plan_outputs.check_output_paths: a code task's Predicted path is scratch output under the work folder or git-ignored (never committed)
IGNORED_DONE_PREFIX = "ignored-done:"  # error prefix of plan_outputs.check_output_paths: a path-like token on a Done/Goal/Test line is git-ignored
WORKTREE_PATH_PREFIX = "worktree:"  # error prefix of plan_outputs.check_worktree_paths: an Outputs:/Predicted paths: entry resolves outside the job worktree
AFFECTED_ENTRY_PREFIX = "affected-entry:"  # error prefix of plan_entry_paths.check_affected_entries: an Affected tests: entry is not one test file path that exists or is a stage Predicted path
REPORT_PATH_PREFIX = "report-path:"  # error prefix of plan_entry_paths.report_path_problems: a report task's Test line names its work-folder or git-ignored Outputs path by a relative path
IGNORED_PATH_PREFIX = (
    "ignored-path:"  # error prefix of plan_entry_paths.ignored_path_problems: a non-report task Predicted path is git-ignored or outside the job worktree
)
DIGEST_PIN_PREFIX = (
    "digest-pin:"  # error prefix of plan_entry_paths.digest_pin_problems: a Goal or Done pins a container registry digest (an ops step, not a code task)
)
ABS_PATH_PREFIX = "outputs-abs:"  # error prefix of plan_outputs.check_abs_main_paths: a report or research task's Outputs:/Test: names an absolute path under the main checkout
IGNORED_DONE_FIELDS = ("Done", "Goal", "Test")  # the task fields whose path-like tokens plan_outputs scans
IGNORED_DONE_EXT_RE = r"\.[A-Za-z0-9]{1,8}$"  # a token with a file extension is a path (a token with a slash is one too)
IGNORED_DONE_URL = "://"  # a token with this mark is a URL, never a path
IGNORED_DONE_TRIM = "`'\"()[]<>,;:."  # punctuation stripped from both ends of a token before the path test
RESEARCH_PREFIX = "research:"  # error prefix of plan_research.check_research: a research task has one tracked Outputs: path and a later task that depends on it names that path
RESEARCH_HINT_PREFIX = "research-hint:"  # warning prefix of plan_research_hint.check_research_hint: a Goal/Done with a trigger word and no research dependency
RESEARCH_WEB_PREFIX = "research-web:"  # error prefix of plan_research.check_research: a research task's Goal names a web source (scout has no web access: an ops step runs the researcher agent)
RESEARCH_WEB_RE = r"://|\bon the web\b|\bonline\b|\bupstream (docs|source|project)\b"  # a research Goal with one of these marks needs web access (plan_research.check_research)
RESEARCH_TEST_USE = (
    "a dev task (Type: code) that writes that file and runs its own Test: line"  # the fix the research Test: error names (plan_research.check_research)
)
NEEDS_PREFIX = "plan-gap:"  # error prefix of plan_needs.check_needs: a `Needs: <path> :: <literal>` line whose repo file is missing or lacks the literal, and no dependency creates it
NEEDS_SEP = "::"  # separates the repo path from the literal on a `Needs:` line
WIRING_DIRS_KEY = "wiring_dirs"  # pipeline.json key: list of source dirs; a new module under one needs a mount (plan_wiring.check_wiring); absent = no check
WIRING_PREFIX = "wiring:"  # error prefix of plan_wiring.check_wiring: a new module under a wiring dir has no tracked mount point in its task and no dependent `Mounts:` header
REACH_PREFIX = "reach:"  # warning prefix of plan_wiring.check_wiring: a task with a `Mounts:` header has no Done line naming an entry proof
MOUNTS_FIELD = "Mounts"  # task header field: `Mounts: task-N` names the new-module task this task mounts
REACH_PROOF_RE = r"\b(?:entry|bundle|built|cli|route|e2e)s?\b"  # a Done line naming one of these proves the mount is reached (not only a harness, mock or fake)
E2E_GLOBS_KEY = "e2e_globs"  # pipeline.json key: globs of a task's Predicted paths that make the task end-to-end (plan_e2e.check_e2e); [] or absent = no check
E2E_HARNESS_KEY = "e2e_harness"  # pipeline.json key: repo files of the end-to-end harness; an end-to-end task predicts one or depends on a task that does (plan_e2e.check_e2e); [] or absent = no check
E2E_MOCK_PREFIX = "e2e-mock:"  # warning prefix of plan_e2e.check_e2e: an end-to-end task's Goal or Done says mock, stub or fake with no `Mock of:` line naming a consumer path that exists or is predicted
E2E_HARNESS_PREFIX = (
    "e2e-harness:"  # warning prefix of plan_e2e.check_e2e: an end-to-end task has no e2e_harness file that exists or is predicted by it or a dependency
)
MOCK_OF_FIELD = "Mock of"  # task field: `Mock of: <path> <symbol>` names the consumer that a mock stands in for (plan_e2e.check_e2e)
MOCK_WORD_RE = r"\b(?:mock|stub|fake)s?\b"  # a Goal or Done line with one of these words is a mock claim (plan_e2e.check_e2e)
E2E_PREFIX = "e2e:"  # error prefix of plan_check.ui_e2e_problems: a `flags: ui` stage where no task in any wave has a Done line naming an end-to-end flow
E2E_DONE_RE = r"(?is)(?=.*\b(?:e2e|end-to-end)\b)(?=.*\b(?:server|browser)\b)"  # a Done line naming an end-to-end flow against a real server or browser (not only mock or unit tests)
COVERS_FIELD = "Covers"  # task header that names the facts about a task (task_text.covers); a reader lets it decide and reads prose only when it is absent
COVERS_E2E = "e2e"  # Covers value: the task is an end-to-end flow against a real server or browser (task_text.e2e_task)
COVERS_PER_FILE = "per_file"  # Covers value: the task is a per-file task (the per-file prose phrases)
COVERS_NO_LINE_CITES = "no_line_cites"  # Covers value: the task cites no path:line
COVERS_MOCK = "mock"  # Covers value: the task is a mock claim (MOCK_WORD_RE)
COVERS_SUBPROCESS = "subprocess"  # Covers value: the task runs a subprocess
COVERS_NONE = "none"  # Covers value: the task has none of the facts; alone it gives an empty set, mixed with another value it is invalid
COVERS_VALUES = (
    COVERS_E2E,
    COVERS_PER_FILE,
    COVERS_NO_LINE_CITES,
    COVERS_MOCK,
    COVERS_SUBPROCESS,
    COVERS_NONE,
)  # every value a Covers header may name, e2e first
START_BLOCKING_KINDS = ("e2e",)  # plan check error kinds (the word before the colon) that stop cs-wave run from starting a stage (plan_start_gate)
START_DONE_WORDING = {
    "e2e": "Done: an end-to-end flow runs in a browser against the running server and passes"
}  # the exact Done wording a task needs to clear each start-blocking kind
UI_FLAG_PREFIX = "ui-flag:"  # error prefix of plan_check.ui_flag_problems: a task's `UI:` line disagrees with its Predicted paths (is_ui_path) or its title
TOOLBLOCK_PREFIX = (
    "tool-block:"  # error prefix of plan_toolblock.check_toolblock: a Test/Done names a JS tool whose smoke probe fails and the task has no ops-N dependency
)
KNIP_PROD_PREFIX = "knip-prod:"  # error prefix of plan_toolblock.check_toolblock: a Test/Done runs knip --production while the knip config has no entry key
QUOTE_MISSING_PREFIX = (
    "quote-missing:"  # error prefix of plan_quotes.check_quotes: a quoted message in a Done line is in no tracked file and the task text does not create it
)
QUOTE_WORDS = ("warning", "message", "text", "prints")  # the Done words that introduce a quoted message (plan_quotes)
QUOTE_MIN_LEN = 12  # a quoted string shorter than this is not checked (plan_quotes)
TOOLBLOCK_TOOLS = ("madge", "knip", "eslint")  # JS tools whose Test/Done use plan_toolblock probes (a word match, not a file name)
KNIP_PROD_CMD = "knip --production"  # the Test/Done text that marks a knip production run (plan_toolblock)
OPS_DEP_PREFIX = "ops-"  # task-id prefix of a manual ops row: a task that depends on one is exempt from tool-block (plan_toolblock)
STRESS_PREFIX = "stress:"  # error prefix of plan_no_stress.stress_problems: a task's Done line asks for a run under artificial CPU stress
STRESS_DONE_RE = r"(?i)\b(?:under (?:cpu |artificial )?load|artificial (?:cpu )?load|cpu burners?|busy loops?|stress-ng|while stressing)\b"  # a stress phrase in a Done line (plan_no_stress); a word boundary on each end
STRESS_NEG_RE = r"(?i)\b(?:no|not|never|without|avoid|avoids|against|forbid|forbids|ban|bans|refuse|refuses|reject|rejects|prevent|prevents|block|blocks)\b"  # a forbidding word before a stress phrase: the Done line forbids the stress, so it is no request
STRESS_NEG_WORDS = 4  # a forbidding word exempts a stress phrase when it is among this many words before the phrase (plan_no_stress)
REPORT_PROSE_PREFIX = "report-prose:"  # warning prefix of plan_report_claims.report_claim_problems: a Done criterion that only the dev report can satisfy
CRITERION_ID_RE = r"\b(C\d+):"  # a labelled Done criterion `Cn:` (plan_report_claims); group 1 is the id
REPORT_PROSE_RE = r"(?i)\b(?:the\s+dev\s+report|the\s+report|dev\s+report)\s+(?:records?|describes?|names?|lists?)\b"  # a Done criterion whose subject is the dev report (plan_report_claims); a word boundary on each end
UNVERIFIED_CLAIM_PREFIX = "unverified-claim:"  # warning prefix of plan_report_claims.report_claim_problems: a Done line that states a test fails before the fix
UNVERIFIED_CLAIM_RE = (
    r"(?i)\bfails?\s+before\s+(?:the\s+)?fix\b"  # a Done line claiming a test fails before the fix (plan_report_claims); a word boundary on each end
)
DEP_CONTRACT_PREFIX = "dep-contract:"  # warning prefix of plan_done_contract.dep_contract_problems: a Done cites a missing file of a dependency and a symbol that the dependency's Goal and Done never name
LEAD_CLAIM_PREFIX = (
    "lead-claim:"  # warning prefix of plan_done_contract.lead_claim_problems: a Done line claims a step only the lead can make, with no lead-verified mark
)
LEAD_CLAIM_RE = r"(?i)\b(?:git\s+push|push(?:es|ed)?\s+(?:the\s+)?(?:branch|commits?|changes?|to\s+\S+)|merges?\s+(?:the\s+|a\s+)?(?:PR|pull\s+request)|deploys?|deployed|publish(?:es|ed)?)\b"  # a Done phrase only the lead can make (plan_done_contract); a word boundary on each end
CODE_SPAN_RE = r"`[^`]*`"  # a backtick code span: a phrase quoted in code is a mention, not a claim (plan_done_contract)
SCREENSHOT_FILE_RE = r"(?i)[\w./-]+\.png\b"  # a screenshot file named in a Done line (plan_done_contract); each distinct name counts once
MAJOR_ROW_RE = r"\bMajor\b"  # a Major row named in a Done line (plan_done_contract); each match counts once
REPORT_FIX_SIZE_PREFIX = "report-fix-size:"  # warning prefix of plan_done_contract.report_fix_size_problems: a code task's Done names more screenshot files or Major rows than the limits
SCREENSHOT_FILE_LIMIT = 3  # most distinct screenshot files one code task's Done may name; more is a warning, the limit itself is silent
MAJOR_ROW_LIMIT = 3  # most Major rows one code task's Done may name; more is a warning, the limit itself is silent
PINS_PREFIX = "pins:"  # error prefix of plan_pins.check_pinned_tests: a task edits a data or setting file that a test pins, and does not list that test
PIN_DATA_EXTS = (".json", ".txt", ".csv", ".toml", ".yaml", ".yml")  # a Predicted path with one of these ends is a data file a test may pin
PIN_DATA_DIR = "configuration"  # a Predicted path under a folder of this name is a setting file (plan_pins)
PIN_PY_WORDS = ("word list", "default")  # a .py Predicted path is data when its name and one of these words are in the task text (plan_pins)
PINNED_TESTS_FIELD = "Pinned tests"  # the task-file line that names the tests pinning its data files: they count as listed under Predicted paths (plan_pins); not a predicted file
E2E_ADVISORY_PREFIX = "e2e-advisory:"  # warning prefix of the e2e rule for a finish phase and fix tasks (used by the next task of this stage)
DOCS_COUNT_PREFIX = "docs-count:"  # warning prefix of the docs-count rule (a task that writes a count or line number into docs)
DOCS_COUNT_RE = (
    r"(?i)line numbers?|path:line|count of|number of (files|lines|tests|functions|symbols)|\bN lines"  # a docs line that pins a count or a line number
)
DOCS_COUNT_MSG = (
    "describe the behaviour instead and cite code by symbol; do not write counts or line numbers into a hand-written doc"  # tail of the docs-count error line
)
HAND_DOC_DIRS = ("docs/", f"{PIPELINE_SRC_DIR}/practices/")  # a hand-written doc is a .md path under one of these folders (plan_docs_counts)
HAND_DOC_NAMES = ("ORCHESTRATOR.md",)  # a hand-written doc by file name (plan_docs_counts)
TESTCMD_WARN_PREFIX = "testcmd:"  # prefix of plan_testcmd.check_bare_test_runner, an error since the M25 retro (the name stays: plan_check re-exports it)
TESTRUNNER_PREFIX = "testrunner:"  # prefix of plan_testcmd.check_bare_test_runner when no test command is named and a Test line runs bare pytest with no `uv run` (any probe result)
TESTRUNNER_PROBE = ("python3", "-c", "import pytest")  # argv of the probe: exit 0 means pytest imports here
TESTRUNNER_PROBE_TIMEOUT_S = 30  # seconds the probe may run before it counts as a failure
TESTRUNNER_WORKING_FORM = "uv run --with pytest python -m pytest"  # the runner the `testrunner:` error names
MARKER_EMPTY_PREFIX = "marker-empty:"  # prefix of plan_marker_select.check_empty_marker: a `-m EXPR` Test: part selects no test
MARKER_COLLECT_ARGV = (
    "python3",
    "-m",
    "pytest",
    "--collect-only",
    "-q",
)  # argv that lists the tests of a Test: part, run in the workspace (the probe's interpreter)
MARKER_COLLECT_TIMEOUT_S = 120  # seconds the collect run may take before the check reports it cannot collect
MARKER_NO_PYTEST_RE = r"No module named pytest\s*$"  # stderr tail of a collect run whose interpreter has no pytest; the part is skipped (plan_marker_select)
MARKER_EMPTY_EXIT = 5  # pytest exit code when no test was collected; any other non-zero exit is a collect failure
MARKER_OPT = "-m"  # the pytest option whose next token is the marker expression (plan_marker_select)
MARKER_PYTEST_WORDS = ("pytest", "py.test")  # the command word that starts a pytest call (plan_marker_select)
MARKER_PYTEST_PATH_SUFFIXES = ("/pytest", "/py.test")  # a pytest command given by full path, `/usr/bin/pytest` (plan_marker_select)
MARKER_NODE_SEP = "::"  # the pytest node-id separator: `tests/a.py::test_x` (plan_marker_select)
MARKER_TEST_FILE_SUFFIX = ".py"  # a Test: line word ending with this names a test file (plan_marker_select)
TESTCMD_HINT_KEY = "test_command_hint"  # pipeline.json: the project's real test command (what a `Test:` line should run instead of bare pytest); when unset a `gates` command that runs pytest through a wrapper is used
BARE_RUNNER_RE = r"^(?:pytest|py\.test|(?:python[\d.]*)(?:\s+-\w+)*\s+-m\s+pytest)(?:\s|$)"  # a command that starts pytest with no wrapper
AFFECTED_MIN_STEM = 4  # a file name stem shorter than this (`io`, `app`) matches too much to say which tests use it
AFFECTED_MAX_TESTS = 10  # more tests than this mention one name: it is too common to say which assert the old behaviour, no warning
AFFECTED_CODE_EXTS = (
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".py",
    ".rs",
)  # only code files and code tests are matched by name (data, docs and styles are named by far too many tests)
AFFECTED_TEST_DIRS = {"test", "tests"}  # a file under a directory of this name is a test file
AFFECTED_SOURCE_ROOT = f"{PIPELINE_SRC_DIR}/tools"  # import root of the pipeline package: a planned path maps to its dotted module under it; its `tests` dir is scanned for importers
AFFECTED_SHOWN = 5  # tests named in one `affected:` line
SNAPSHOT_SUFFIXES = (
    ".html",
    ".htm",
    ".svg",
    ".xml",
)  # default markup suffixes of a Predicted path whose snapshot tests join its Affected tests (plan_affected_set.expected_tests)
SNAPSHOT_SUFFIXES_KEY = "snapshot_suffixes"  # the project pipeline.json key that replaces SNAPSHOT_SUFFIXES
SNAPSHOT_MARKERS = (
    "toMatchSnapshot",
    "toMatchInlineSnapshot",
    "toMatchFileSnapshot",
    "assert_snapshot",
)  # default snapshot calls a test file holds to count as a snapshot test
SNAPSHOT_MARKERS_KEY = "snapshot_markers"  # the project pipeline.json key that replaces SNAPSHOT_MARKERS
AFFECTED_MARKUP_ROOTS = (
    ".",
)  # repo paths searched for the snapshot tests of a markup Predicted path: the tracked test-named files under them (default: the whole repo); affected.py repeats it
AFFECTED_MARKUP_ROOTS_KEY = "affected_markup_roots"  # the project pipeline.json key that replaces AFFECTED_MARKUP_ROOTS
NEG_WARN_PREFIX = "neg:"  # warning prefix of that rule; plan_check.errors_of never fails on it
SKIP_GATE_RE = r"pytest\.mark\.skipif|pytest\.skip\("  # a task file that skips a test: cs-qrun exits 3 on it (plan_rules.check_skip_gate)
SKIP_GATE_WARN_PREFIX = "skip-gate:"  # warning prefix of that rule; plan_check.errors_of never fails on it
SKIP_GATE_MSG = "cs-qrun exits 3 on a skipped test; use a registered marker the conftest deselects when its precondition is missing"
SCAN_TOOLS = ("vulture", "knip")  # scan tools the dev sandbox lacks: a Goal, Test or Done line that runs one fails plan check (plan_scan_tool.check_scan_tool)
SCAN_TOOL_PREFIX = "scan-tool:"  # error prefix of plan_scan_tool.check_scan_tool: a task file runs a scan tool outside the dev sandbox allowlist
SCAN_FIELD_RE = (
    r"(?im)^(?:goal|test|done)\b[^\n:]*:(.*)$"  # the Goal, Test and Done lines of a task file: only these are searched for a scan tool (a Hit list line is not)
)
SCAN_TOOL_LOOK_RE = (
    r"(?<![\w./-]){tool}(?![\w/-]|\.\w)"  # a scan tool name as a whole word, not a longer word and not a file name (knip.json); `{tool}` is filled per tool
)
SCAN_TOOL_MSG = "a lead or scout step runs the tool and writes the hit list into the task file under a Hit list: line; the task does not run it"
GENERATED_MARKER_KEY = "generated_marker"  # pipeline.json: regex; a tracked file whose first GENERATED_HEAD_LINES lines match it is a generated file
GENERATED_MARKER_RE = r"(?i)generated by|do not edit"  # default of `generated_marker`
GENERATED_HEAD_LINES = 5  # lines at the top of a file searched for the generated marker
GENERATED_WARN_PREFIX = "generated:"  # warning prefix of plan_rules.check_generated_paths; plan_check.errors_of never fails on it
NEW_TEST_GLOB = "test_*.py"  # name of a new test file a task creates (plan_rules.check_new_test_run)
NEW_TEST_RUN_PREFIX = "test-run:"  # error prefix of plan_rules.check_new_test_run: the new test file no Test line runs
PYTEST_NAME = "pytest"  # a Test: command token with this basename is a pytest run (plan_collect.collect_problems)
PYTEST_COLLECT_FLAG = "--collect-only"  # appended to a pytest Test: command: it lists the tests without running them
PYTEST_NO_TESTS_EXIT = 5  # pytest exit code when no test was collected (plan_collect.collect_problems: a zero-test selector)
PYTEST_COLLECT_TIMEOUT_S = 120  # one `--collect-only` run of a pytest Test: command
GAP_HISTORY_FILE = "plan-gap-history.jsonl"  # plan folder file: one JSON line per plan review with its gap keys and gap lines (plan_gap_keys.record_gaps)
GAP_HISTORY_KEYS_FIELD = "keys"  # field of a history line: the class key of each gap of that review (plan_gap_keys)
GAP_HISTORY_GAPS_FIELD = "gaps"  # field of a history line: the GAP lines of that review (plan_gap_keys)
GAP_CLASS_OTHER = "other"  # class key of a GAP line that no GAP_CLASS_RULES entry matches (plan_gap_keys.gap_key)
GAP_CLASS_RULES = (  # (class key, regex) in order: the first regex that finds a match in a GAP line gives its class (plan_gap_keys.gap_key)
    ("missing-gate", r"(?i)\bgates?\b|\bccn\b|\bcov\b"),
    ("uncovered-item", r"(?i)\bowner\b|\bno task\b|\buncovered\b"),
    ("wrong-path", r"(?i)\bpredicted paths?\b|\bwrong paths?\b|\bnonexistent\b"),
)
REPEAT_GAP_PREFIX = "repeat-gap:"  # error prefix of plan_check_stage: a gap class that the last two plan reviews both hold (plan_gap_keys.consecutive_repeats)
PARALLEL_HINT_GAP_KEY = (
    "parallel_hint_gap"  # project setting (pipeline.json): how many actionable parallel pairs plan_parallel tolerates before it prints its gap line
)
PARALLEL_HINT_GAP_DEFAULT = 0  # the gap when the project setting is absent: any actionable pair prints the gap line
GAP_CHECKLIST_HEAD = "Gap list of the previous plan review. Fix each one; a gap that comes back again is a repeat:"  # first line of plan_gap_keys.gap_checklist

ACCEPTANCE_NONE_TAG = "none:"  # tag of the one Plan.md checklist line that stands for an empty acceptance checklist: `- none: <reason>`, the reason required

FOREIGN_REPO_TEST = PIPELINE_SRC_DIR + "/tools/tests/test_foreign_repo.py"  # holds NEEDS_CLAUDE_SAFE: the tests a bare copy cannot run (plan_bare_copy)
AGENT_CAP_TEST = PIPELINE_SRC_DIR + "/tools/tests/test_agent_rules.py"  # pins each agent prompt's byte cap (the agent_caps folder; plan_bare_copy)
AGENT_PROMPTS_DIR = PIPELINE_SRC_DIR + "/agents/"  # the agent prompt folder (plan_bare_copy); not paths.AGENTS_DIR, the absolute home agents dir
REPO_READ_RE = r"settings|pipeline\.json|scripts/|docs/|agents/|\.ruff-baseline|run\.sh|entrypoint\.sh|lint-tools\.sh|pipeline_auto\.py|repo_root|repo_layout|cs-wave|cs-qrun|-m pytest"  # a Test or Done text with one of these marks reads a file only claude-safe has (plan_bare_copy)
LS_TREE_ARGS = ("ls-tree", "-r", "--name-only")  # the git command that lists a ref's tracked files (plan_bare_copy._tracked_at_head)
HEAD_REF = "HEAD"  # the ref _tracked_at_head checks a path against
