"""Headless `claude -p` session flags: the Bash allowlist, serve allowlist, UI paths and test runner patterns."""

import fnmatch
import os

from .backlog import BACKLOG_AGENT_SUBCOMMANDS, BACKLOG_WRAPPER
from .env import ENV_CLAUDE_FLAGS
from .paths import QRUN_PATTERN, REPORT_WRITE_CMD, TOOLS_DIR, cs_names
from .serve import SERVE_HOST, SERVE_SUBCOMMANDS, SERVE_WRAPPER

GUARD_WRAPPERS = frozenset(
    {"cs-cmd-guard", "cs-review-guard", "cs-model-guard"}
)  # hook wrappers settings.json runs; agents never run them, so BASH_ALLOW leaves them out
SNIP_PATH = "/usr/local/bin/snip"  # where it is installed
SNIP_WRAPPER = "snip"  # output-trimming wrapper; `snip run <cmd>` is judged as <cmd> by review_guard.py
SCRATCH_ENV = "TMPDIR"  # env var naming the agent scratch dir: mkdir/mktemp may write under it (review_guard.py)
MODE_CHANGE_TO_EXEC = "mode change 100644 => 100755"  # the `git diff --summary` line a dev's exec-bit flip prints (repair_mode_changes)
ZOMBIE = "Z"  # /proc/<pid>/stat state of an exited-but-unreaped process: session and server scans skip it


# headless `claude -p` sessions
PLAIN_SHELL_TOOLS = (
    "mkdir",
    "cat",
    "head",
    "tail",
    "wc",
    "sort",
    "uniq",
    "cut",
    "echo",
    "ls",
    "jq",
    "grep",
)  # plain tools every headless role may run (owner decision: fine inside the container); read-only except mkdir; no `find` (-exec/-delete cannot be blocked for non-reviewer roles), no rm/sed/awk/tee/xargs
QRUN_CHAIN_READ_ONLY: tuple[str, ...] = (
    "ls",
    "echo",
    "wc",
    "cat",
    "head",
    "tail",
    "test",
)  # commands that may follow `qrun ... &&` (pipeline/qrun_chain.py: cmd_guard and plan_testcmd): read-only, and no redirect or substitution in the part
QRUN_PIPE_TAIL: tuple[str, ...] = (
    "head",
    "tail",
    "wc",
)  # the only command that may end a pipe after qrun (`cs-qrun -- x | tail -5`): it only trims or counts the output (pipeline/qrun_chain.py pipe_tail_ok)
QRUN_SEQUENCE_READ_ONLY = tuple(w for w in QRUN_CHAIN_READ_ONLY if w != "test")  # those that may follow it behind `;` or a new line: `test` sets the status
# With git (GIT_PLAIN_READS) the whole list of what may follow a qrun call: none has an option that writes a file, and cmd_guard refuses the options of rg
# and the sed scripts that run a program or write.
QRUN_FOLLOWERS = ("ls", "cat", "head", "tail", "wc", "echo", "grep", "rg", "sed")
QRUN_SHELL_ENDERS = ("exec", "trap")  # shell words that may not stand before a qrun call: they take its output away or change how the shell ends
QRUN_SHELL_TEXTS = ("eval", "source", ".")  # shell words that may do the same in a text no guard reads: then nothing follows the run behind `;`
RUN_FOLDER_OPTS = ("-C", "--prefix", "--directory", "--test-dir")  # options with which a build or test tool works in a named folder (pipeline/run_place.py)
TIMEOUT_VALUE_FLAGS = frozenset({"-k", "--kill-after", "-s", "--signal"})  # `timeout` flags whose value is the next word
DENIED_CMD_MAX = 600  # chars of each denied command kept in metrics.jsonl `denied`
PY_INLINE = "python3 -I -c"  # inline python; owner accepts that `python -c` can write anywhere
PY_STDIN = "python3 -I -"  # python read from stdin (a heredoc body)
SED_PRINT_ALLOW = (
    "sed -n *"  # `sed -n 'A,Bp' file` only: cmd_guard denies every other sed form (-i, -e, -f, w/e/r commands) before it runs; owner decision 2026-11-17
)
SED_ADDR = r"(?:\d+(?:~\d+)?|\$|/[^/$`\\*?\[\]{}()|&;<>'\"\n]*/)"  # one sed address: line N, step N~M, last line $, or /regex/ (no shell-expanded or glob or newline characters in the regex: a `$(...)` or backtick would run before sed)
SED_QUOTED_ADDR = r"(?:\d+(?:~\d+)?|\$|/(?:[^/\\\n]|\\[^\n])*/I?)"  # the same with any regex: only for a command in which the shell expands nothing


def _sed_print_script(addr: str) -> str:
    """-> the pattern of a sed script that only reads: print commands joined by ; or a newline, each with one or two addresses ADDR (the second also as
    `+N` or `~N`) or none, and each `p` or a block `{...}` that holds only `p` and `d` commands. ADDR takes a whole regex, so a ; inside one joins nothing."""
    span = rf"(?:{addr}(?:,(?:{addr}|[+~]\d+))? ?)?"
    return rf"{span}(?:p|{{{span}[pd](?:[;\n]{span}[pd])*}})(?:[;\n]{span}(?:p|{{{span}[pd](?:[;\n]{span}[pd])*}}))*"


SED_PRINT_SCRIPT = _sed_print_script(SED_ADDR)  # also safe without quotes
SED_QUOTED_SCRIPT = _sed_print_script(SED_QUOTED_ADDR)
BUSY_LOOP_NOOP = frozenset(
    {":", "true", "continue"}
)  # shell words that do no work: a loop whose body holds only these (and nothing else) spins the CPU; cmd_guard_loops.busy_loop_why denies it
BUSY_LOOP_WAIT = frozenset(
    {"sleep", "read", "wait"}
)  # shell words that wait in a loop head (`while sleep 5`, `while read line`, `while wait -n`): a loop whose head runs one does not spin; cmd_guard_loops.busy_loop_why allows it
BASH_ALLOW = (  # `Bash(<pattern>)` entries of the headless allowlist; a compound command needs every part allowed
    f"python3 -I {TOOLS_DIR}/*",
    f"{PY_INLINE} *",
    PY_STDIN,
    f"{PY_STDIN} *",
    *(f"{t} *" for t in PLAIN_SHELL_TOOLS),
    "lp *",
    SED_PRINT_ALLOW,
    "mktemp *",
    "export *=*",
    "cd *",
    "node *",
    "scripts/*",
    "bash scripts/*",
    "cargo *",
    "git *",
    "cmake *",
    "ctest *",
    "make *",
    "snip *",
    f"{SNIP_PATH} *",  # snip = the output-trimming wrapper agents put before commands
    '"snip" *',  # harmless: a live `claude -p` test (2026-11-09) shows a quoted head already matches the unquoted pattern, so these two entries fix nothing
    f'"{SNIP_PATH}" *',
    *(
        f"{n} *" for n in cs_names() if n not in GUARD_WRAPPERS and n not in (SERVE_WRAPPER, BACKLOG_WRAPPER, REPORT_WRITE_CMD.split()[0])
    ),  # every cs-* wrapper of paths.json except the guard hooks; a new tool needs no edit here
    *(
        f"{SERVE_WRAPPER} {s}{arg}" for s in SERVE_SUBCOMMANDS for arg in ("", " *")
    ),  # servectl: only its start/stop/list subcommands (the server wrapper, see SERVE_SUBCOMMANDS)
    *(
        f"{BACKLOG_WRAPPER} {s}{arg}" for s in BACKLOG_AGENT_SUBCOMMANDS for arg in ("", " *")
    ),  # cs-backlog: agents run only its add, list and seen subcommands (BACKLOG_AGENT_SUBCOMMANDS); cmd_guard_rules.backlog_why denies the rest
    REPORT_WRITE_CMD,
    f"{REPORT_WRITE_CMD} *",
)
SERVE_ALLOW = (  # localhost-only static serve for web-tester / ux-reviewer
    f"python3 -m http.server --bind {SERVE_HOST} *",
    f"python3 -I -m http.server --bind {SERVE_HOST} *",
)
UI_PATHS = (
    "*.html",
    "*.css",
    "*.js",
    "*.jsx",
    "*.ts",
    "*.tsx",
    "*.vue",
    "*.svelte",
    "*.wasm",
)  # changed files that make a UI check mandatory; the setting `ui_paths` replaces it
BROWSER_MCP_SERVER = "chrome-devtools"  # the MCP server with the browser tools of web-tester and ux-reviewer (their agent files name its tools)
BROWSER_BINARIES = (  # the browsers ux_shots.js starts without a window, the first one found wins; its CHROME_NAMES is the same list (test_ux_shots_args.py)
    "/usr/local/bin/chrome-nonroot",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
)
BROWSER_DRIVER = "node"  # the program that runs ux_shots.js
MCP_TOOL_PREFIX = "mcp__"  # a tool of an MCP server is named mcp__<server>__<tool>
MCP_CONFIG_FLAG, STRICT_MCP_FLAG = "--mcp-config", "--strict-mcp-config"  # claude options: the servers of a session; only these, none of the host
OTHER_ALLOW = f"ToolSearch {MCP_TOOL_PREFIX}{BROWSER_MCP_SERVER}"  # allowed non-Bash tools
AGENT_TUNING_FLAGS = (  # per-session token trim: no slash commands, only the run's own MCP config, no per-machine prompt sections
    "--disable-slash-commands",
    STRICT_MCP_FLAG,
    "--exclude-dynamic-system-prompt-sections",
)
# agents that call Skill: disabling slash commands would break it, so claude.py strips AGENT_TUNING_FLAGS for them
TUNING_EXEMPT_AGENTS = ("publisher",)
# the tuning flags come BEFORE `--allowedTools`: that option takes every following word, and the Bash allow patterns that callers append must stay inside its list
PERMISSION_MODE_FLAG = "--permission-mode"  # claude option that sets the permission mode
PERMISSION_MODE_DEFAULT = "acceptEdits"  # headless agents: edits go through, other actions follow the allowlist
PERMISSION_MODE_AUTO = "auto"  # scripts/pipeline_auto.py: claude decides per action (opt-in, no allowlist prompt)
BASE_FLAGS = f"{PERMISSION_MODE_FLAG} {PERMISSION_MODE_DEFAULT} " + " ".join(AGENT_TUNING_FLAGS) + " --allowedTools Read Edit Write Grep Glob"
PROJECT_FILE = "pipeline.json"  # per-project settings file name
TEST_RUNNERS = (  # cmd_guard.py: regexes of command heads that count as a test run; the setting `test_runners` replaces it
    QRUN_PATTERN,
    r"(?:\S*/)?node\s+--test",
    r"(?:\S*/)?pytest",
    r"python3?\s+(?:-\w+\s+)*-m\s+(?:pytest|unittest)",
    r"python3?\s+(?:-\w+\s+)*\S*ptest\.py",
    r"(?:\S*/)?cargo\s+test",
    r"(?:\S*/)?go\s+(?:-C\s+\S+\s+)?test",
    r"(?:\S*/)?npm\s+(?:run\s+)?test",
    r"(?:\S*/)?ctest",
    r"(?:\S*/)?make\s+(?:\S+\s+)*?(?:test|check)",
    r"(?:bash\s+|\./)?(?:\S*/)?scripts/\S+\s+(?:test|check)",
)
COMMAND_HEADS = frozenset(
    {"pytest", "ruff", "mypy", "python", "python3", "pip", "npm", "npx", "uv", "bash", "sh", "docker", "sudo", "apt", "apt-get", "curl", "wget"}
)  # first words that make a backticked Done span a command for the plan check (plan_allowed); a symbol or file name is no command
SESSION_CMD_PREFIX = "sessioncmd:"  # error prefix of plan_allowed.check_session_commands


SESSION_ALLOW = (*BASH_ALLOW, *SERVE_ALLOW)  # the Bash allowlist of each headless session; the plan check reads it too, so there is one list


def claude_flags() -> str:
    """-> the headless `claude -p` flag string: BASE_FLAGS, the Bash allowlist (SESSION_ALLOW), OTHER_ALLOW."""
    return f"{BASE_FLAGS} " + " ".join(f"'Bash({a})'" for a in SESSION_ALLOW) + f" {OTHER_ALLOW}"


def scratch_allow(scratch) -> tuple[str, ...]:
    """-> `Bash` patterns that let an agent run python script files from its own SCRATCH dir (`python3 -I <scratch>/x.py args`); () without a scratch dir. unzip/tar -x into scratch are not expressible safely (a `*` argument could add a second -d/-C), so they stay denied."""
    return (f"python3 -I {scratch.rstrip('/')}/*",) if scratch else ()


def ui_paths(cfg=None) -> tuple[str, ...]:
    """-> globs of the files whose change makes the final UI check mandatory: cfg `ui_paths` or UI_PATHS."""
    return tuple((cfg or {}).get("ui_paths") or UI_PATHS)


def is_ui_path(path, cfg=None) -> bool:
    """-> True when `path` or its basename matches a ui_paths glob of cfg: the rule that makes the UI check mandatory."""
    return any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch(os.path.basename(path), g) for g in ui_paths(cfg))


UX_FLOWS_KEY = (
    "ux_flows"  # setting: path (relative to the repo root) of the project's `steps.json` of named UI flows (ux_shots.js format plus optional `covers` globs)
)
WEBTEST_BATCH = 4  # UI tasks one web-tester step checks (each with all its done criteria); more UI tasks get more steps
WEBTEST_EFFORT = "medium"  # reasoning effort of the final browser check
WEBTEST_WIDTHS = "phone 390px and desktop 1280px"  # widths the browser check names in its brief
WEBTEST_STEP = "final-webtest"  # id of the first browser-check batch; later batches add WEBTEST_BATCH_SUFFIX, fix-task batches WEBTEST_FIX_SUFFIX, a re-check WEBTEST_AGAIN_SUFFIX
WEBTEST_BATCH_SUFFIX, WEBTEST_FIX_SUFFIX, WEBTEST_AGAIN_SUFFIX = "-b", "-f", "-2"
TEST_LINES_STEP = "test-lines"  # the Test lines of every merged task once more before the stage lands, when a commit came after their last green run
FINAL_TEST_STEP = "final-test"  # the final verification of a stage
FINAL_TEST_AGAIN_STEP = f"{FINAL_TEST_STEP}-2"  # the same after its fix round
FINAL_TEST_RERUN_STEP = "final-test-rerun"  # one automatic rerun of a failed final-test when the stage head moved since that run
FINAL_TEST_STEPS = (FINAL_TEST_STEP, FINAL_TEST_RERUN_STEP, FINAL_TEST_AGAIN_STEP)  # a green one proves the head of its dispatch
FIX_WEB_STEP = "fix-plan-web"  # the fix round after a failed browser check
UX_FLOW_ACTIONS = ("click", "type", "press", "wait", "eval")  # action keys of one flow step (ux_shots.js runAction)


def ux_flows(cfg=None) -> str:
    """-> the `ux_flows` path of cfg (repo-relative), '' when none is configured."""
    return str((cfg or {}).get(UX_FLOWS_KEY) or "")


WEBTEST_SKIP_MARK = "UNVERIFIED-WEB"  # first word of the visible line a skipped browser check leaves in its report, the retro digest and the PR body
WEBTEST_SKIP_LINE = (
    WEBTEST_SKIP_MARK
    + ": skipped: no browser tools ({tools}) in headless sessions; the UI of tasks {ids} was not checked in a browser. Check it by hand, install "
    + f"Chrome or Chromium and {BROWSER_DRIVER} on this host, or name a {BROWSER_MCP_SERVER} server with {MCP_CONFIG_FLAG} in {ENV_CLAUDE_FLAGS}."
)
WEBTEST_OWN_TESTS_KEY = "webtest_tools_available"  # the setting that `ui.own_browser_tests` of pipeline.json sets, with the opposite value
WEBTEST_OWN_TESTS_LINE = (
    WEBTEST_SKIP_MARK + ": skipped: the project's own checks test the UI in a browser (`ui.own_browser_tests`), so no session looked at the UI of tasks {ids}."
)

UX_SKIP_STEP = "audit-ux"  # id of the ux audit step: on a ui stage with no ux block in AUDIT.md it is the script step that records the review skipped
UX_SKIP_LINE = (
    WEBTEST_SKIP_MARK + ": skipped: no ux block in AUDIT.md on this ui stage, so the UI was not reviewed. Add a ```ux block to AUDIT.md."
)  # the visible line that step leaves in its report; webskip.skips returns it

WEBTEST_NO_TOOLS_RE = (
    r"no browser tools"  # regex (case-insensitive) a web-tester report carries when it could not run the browser check because no browser tools exist
)


def own_browser_tests(cfg=None) -> bool:
    """-> True when the project says that its own checks test the UI in a browser: no web-tester session runs for the final browser check then."""
    return (cfg or {}).get(WEBTEST_OWN_TESTS_KEY) is False


def test_runners(cfg=None) -> tuple[str, ...]:
    """-> regex strings for test-run command heads: cfg `test_runners` or TEST_RUNNERS."""
    return tuple((cfg or {}).get("test_runners") or TEST_RUNNERS)


DEFAULT_FLAGS = claude_flags()


def ops_flags(d=None) -> list[str]:
    """ops only: the rm pattern for cleanup under <run dir>/.work/<stage>/ (default: the process cwd)."""
    return [f"Bash(rm {d or os.getcwd()}/.work/*)"]


OPS_FLAGS = ops_flags()
READ_ONLY_FLAG = "--read-only"  # retro_numbers.py: print only, do not append lead rows to metrics.jsonl
