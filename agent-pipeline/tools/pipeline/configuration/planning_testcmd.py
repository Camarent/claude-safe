"""Test-command rules of the plan check: the literals of the Test: line checks (plan_testcmd, plan_testroot, plan_regex_clause, plan_toolcmd)."""

QRUN_OP_PREFIX = "qrun-op:"  # error prefix of plan_testcmd.check_qrun_operator
QRUN_OPS = ("!", "&&", "||", "|", ";")  # a word right after `cs-qrun --` that is a shell operator: cs-qrun runs a program, not a shell (exit 127)
QRUN_OP_RE = r"\bcs-qrun\s+--\s+(\S+)"  # the first word after `cs-qrun --` in a Test: line (plan_testcmd.check_qrun_operator)
QRUN_GLOB_PREFIX = "qrun-glob:"  # error prefix of plan_testcmd.check_qrun_glob: a Test: line passes a glob or a bare test path to cs-qrun, which runs no shell
QRUN_GLOB_ARGS_RE = r"\bcs-qrun\s+--\s+(.*)"  # the words after `cs-qrun --` of one Test: command part (plan_testcmd.check_qrun_glob)
QRUN_GLOB_CHARS_RE = r"[*?\[]"  # a glob character in one argument word, quoted or not (plan_testcmd.check_qrun_glob)
# an argument word that gets the glob check: a slash, a file suffix (quoted or not), or an unquoted word (a bare glob such as `test_*`); a quoted word with no
# slash or suffix is not checked; check_qrun_glob owns the rule
QRUN_GLOB_PATH_RE = r"/|\.\w+['\"]?$|^[^'\"]+$"
QRUN_GLOB_TEST_SUFFIX = ".py"  # the suffix of a bare test file given as the cs-qrun program (plan_testcmd.check_qrun_glob)
QRUN_GLOB_SHELLS = ("bash", "sh")  # programs that expand globs themselves: a `-c` script under them is no glob error
QRUN_GLOB_DEV_SCRIPT = "scripts/dev.sh"  # the dev script expands its own test globs (ptest): no glob error under it
QRUN_GLOB_USE = "the test command of the project, <runner> <paths>"  # the runner the qrun-glob error names (plan_testcmd.check_qrun_glob)
CHAIN_PREFIX = "test-chain:"  # error prefix of plan_testcmd.check_test_chain: a Test: line chains commands and one part is neither cs-qrun nor read-only
CHAIN_MIN_PARTS = 2  # parts a chain needs before check_test_chain judges its links (one part is no chain)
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
SHELL_SYNTAX_RE = r"[|;&<>()*?\[{}~#\n]|^\s*(?:!|\w+=)"  # in unquoted text: a command holding one means something else without a shell
TEST_COMMENT_PREFIX = (
    "test-comment:"  # error prefix of plan_testcmd.check_test_comment: a Test: line ends with a trailing ` #` comment the gate reads as an argument
)
TEST_COMMENT_RE = r"""'[^']*'|"[^"]*"|(\s#)"""  # quoted text matches first; group 1 is an unquoted whitespace-then-# (plan_testcmd.check_test_comment)
UNITTEST_PATH_PREFIX = (
    "unittest-path:"  # error prefix of plan_testcmd.check_unittest_path: a Test: line runs `python3 -m unittest <file>.py`, which skips the project runner
)
UNITTEST_PATH_RE = r"\bunittest\s+(?:-\S+\s+)*(\S+\.py)(?=\s|$)"  # the test file a `-m unittest` Test: part names (plan_testcmd.check_unittest_path)
# the runner the unittest-path error names; {name} is the test file basename (plan_testcmd.check_unittest_path)
UNITTEST_PATH_USE = "the test command of the project, with {name}"
COV_TEST_PREFIX = "cov-test:"  # error prefix of plan_testcmd.check_cov_test: the task text asks for --cov but no Test: line runs scripts/dev.sh pytest
COV_TEST_RE = r"--cov(?:-xml)?\b"  # a coverage flag in the task text outside its Test: lines (plan_testcmd.check_cov_test)
# a Test: part that runs the project pytest wrapper, the only runner that takes the coverage flags (plan_testcmd.check_cov_test)
COV_TEST_RUNNER_RE = r"\bscripts/dev\.sh\s+pytest\b"
# warning prefix of plan_toolcmd.check_toolcmd: a task changes a pipeline module that tool_cmd runs as a script, and no test of the task runs it so
TOOLCMD_PREFIX = "toolcmd:"
TOOLCMD_SUBDIR = "pipeline/"  # the tools subfolder whose modules tool sources run through tool_cmd("pipeline/<name>.py") (plan_toolcmd)
TOOLCMD_RE = r"""\btool_cmd\(\s*["']pipeline/([\w.-]+\.py)["']\s*\)"""  # the module names a tool source passes to tool_cmd (plan_toolcmd.tool_cmd_modules)
TOOLCMD_SKIP_DIR = "tests"  # tool folder the tool_cmd scan skips: a test that runs a module is a test, not a caller of it
TOOLCMD_TEST_RE = r"(?:^|/)test_[\w.-]*\.py$"  # a Predicted path or Test: word that names a test file (plan_toolcmd.check_toolcmd)
# error prefix of plan_testcmd.check_timing_guard: a Test: line names a test file with opt-in timing guards (TIMING_TESTS skips them by default)
TIMING_GUARD_PREFIX = "timing-guard:"
TIMING_GUARD_RE = r"\btiming_sensitive\b|\bTIMING_TESTS\b"  # the opt-in skip marks of a test file (plan_testcmd.check_timing_guard)
ISOLATED_PYTEST_PREFIX = "isolated-pytest:"  # error prefix of plan_testcmd.check_isolated_pytest: a Test: line runs python -I -m pytest
ISOLATED_PYTEST_RE = (
    r"\bpython3?\s+-I\s+(?:-\S+\s+)*-m\s+pytest\b"  # python -I -m pytest: -I drops PYTHONPATH and the venv (plan_testcmd.check_isolated_pytest)
)
ISOLATED_PYTEST_USE = "the test command of the project"  # the runner the isolated-pytest error names (plan_testcmd.check_isolated_pytest)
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
# pipeline.json: list of {"runner", "root"}: a test runner runs inside its root, so a Test: path must not repeat the root (plan_testroot.check_vitest_root)
TEST_ROOTS_KEY = "test_roots"
TEST_ROOT_PREFIX = "testroot:"  # error prefix of plan_testroot.check_vitest_root
TEST_CONFIG_PREFIX = "test-config:"  # error prefix of plan_testroot.check_front_config: a front-end Test: line runs where its runner finds no config
FRONT_CONFIG_GLOBS = {  # runner -> basename globs of its config file, matched in one folder (plan_testroot._holds_config)
    "vitest": ("vitest.config.*", "vitest.workspace.*", "vite.config.*"),
    "jest": ("jest.config.*",),
}
FRONT_RUNNERS = tuple(FRONT_CONFIG_GLOBS)  # front-end test runners a Test: line may run, directly, through npx or through a package script (plan_testroot)
FRONT_PKG_CONFIG_KEYS = {"jest": "jest"}  # runner -> the package file key that holds its config (plan_testroot._holds_config)
FRONT_WRAPPERS = ("cs-qrun", "npx", "npm", "pnpm", "yarn", "exec", "dlx", "node", "env", "cross-env")  # words that may stand before a runner and still run it
# wrapper -> its flags whose value is the next word; plan_testroot._command_words drops the flag and its value (`env -u NAME vitest`)
FRONT_WRAPPER_VALUE_FLAGS = {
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
BROWSER_MARKER = "browser"  # the pytest marker name of a browser test (plan_marker_select.check_browser_marker)
BROWSER_MARKER_PREFIX = (
    "marker-browser:"  # error prefix of plan_marker_select.check_browser_marker: a browser test file runs without the browser marker or the build
)
BROWSER_MARK_RE = r"\bmark\." + BROWSER_MARKER + r"\b"  # a test file line that marks a test as a browser test (`@pytest.mark.browser`)
BROWSER_EXPR_RE = r"\b" + BROWSER_MARKER + r"\b"  # a `-m` expression that names the browser marker
WEBTEST_BUILD_KEY = "webtest_build"  # pipeline.json key: the build command a browser test run must hold before its tests (plan_marker_select)
# a Test: line that runs browser tests with another runner than pytest, and a test file that such a runner runs (plan_marker_select.check_browser_marker)
BROWSER_RUN_RE = r"\bplaywright\s+test\b|\bcypress\s+run\b"
BROWSER_IMPORT_RE = r"""(?:from|require\(|import)\s*["'](?:@playwright/test|playwright|puppeteer|selenium-webdriver)["']"""
