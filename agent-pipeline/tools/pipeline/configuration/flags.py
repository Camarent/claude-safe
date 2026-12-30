"""Headless `claude -p` session flags: the Bash allowlist, serve allowlist, UI paths and test runner patterns."""

import fnmatch
import os

from .backlog import BACKLOG_AGENT_SUBCOMMANDS, BACKLOG_WRAPPER
from .paths import QRUN_PATTERN, TOOLS_DIR, cs_names
from .serve import SERVE_HOST, SERVE_SUBCOMMANDS, SERVE_WRAPPER

GUARD_WRAPPERS = frozenset(
    {"cs-cmd-guard", "cs-review-guard", "cs-model-guard"}
)  # hook wrappers settings.json runs; agents never run them, so BASH_ALLOW leaves them out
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
QRUN_HEAD_WRAPPERS = frozenset(
    {"env", "nohup", "time", "exec", "command", "nice", "builtin"}
)  # words dropped before the command head (pipeline/qrun_chain.py strip_prefix); `timeout DURATION` is handled apart
TIMEOUT_VALUE_FLAGS = frozenset({"-k", "--kill-after", "-s", "--signal"})  # `timeout` flags whose value is the next word
DENIED_CMD_MAX = 600  # chars of each denied command kept in metrics.jsonl `denied`
PY_INLINE = "python3 -I -c"  # inline python; owner accepts that `python -c` can write anywhere
PY_STDIN = "python3 -I -"  # python read from stdin (a heredoc body)
SED_PRINT_ALLOW = (
    "sed -n *"  # `sed -n 'A,Bp' file` only: cmd_guard denies every other sed form (-i, -e, -f, w/e/r commands) before it runs; owner decision 2026-11-17
)
SED_ADDR = r"(?:\d+(?:~\d+)?|\$|/[^/$`\\*?\[\]{}()|&;<>'\"\n]*/)"  # one sed address: line N, step N~M, last line $, or /regex/ (no shell-expanded or glob or newline characters in the regex: a `$(...)` or backtick would run before sed)
SED_PRINT_CMD = rf"(?:{SED_ADDR}(?:,{SED_ADDR})?)?p"  # one sed command allowed: print the addressed lines (no address = all lines)
SED_PRINT_SCRIPT = (
    rf"{SED_PRINT_CMD}(?:[;\n]{SED_PRINT_CMD})*"  # a sed script: print commands joined by ; or a newline (SED_ADDR has no ; or newline, so the split is exact)
)
BUSY_LOOP_NOOP = frozenset(
    {":", "true", "continue"}
)  # shell words that do no work: a loop whose body holds only these (and nothing else) spins the CPU; cmd_guard_rules.busy_loop_why denies it
BUSY_LOOP_WAIT = frozenset(
    {"sleep", "read", "wait"}
)  # shell words that wait in a loop head (`while sleep 5`, `while read line`, `while wait -n`): a loop whose head runs one does not spin; cmd_guard_rules.busy_loop_why allows it
BASH_ALLOW = (  # `Bash(<pattern>)` entries of the headless allowlist; a compound command needs every part allowed; pipeline.json `bash_allow` replaces it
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
    "/usr/local/bin/snip *",  # snip = the output-trimming wrapper agents put before commands
    '"snip" *',  # harmless: a live `claude -p` test (2026-11-09) shows a quoted head already matches the unquoted pattern, so these two entries fix nothing
    '"/usr/local/bin/snip" *',
    *(
        f"{n} *" for n in cs_names() if n not in GUARD_WRAPPERS and n not in (SERVE_WRAPPER, BACKLOG_WRAPPER)
    ),  # every cs-* wrapper of paths.json except the guard hooks; a new tool needs no edit here
    *(
        f"{SERVE_WRAPPER} {s}{arg}" for s in SERVE_SUBCOMMANDS for arg in ("", " *")
    ),  # servectl: only its start/stop/list subcommands (the server wrapper, see SERVE_SUBCOMMANDS)
    *(
        f"{BACKLOG_WRAPPER} {s}{arg}" for s in BACKLOG_AGENT_SUBCOMMANDS for arg in ("", " *")
    ),  # cs-backlog: agents run only its add and list subcommands (BACKLOG_AGENT_SUBCOMMANDS); cmd_guard_rules.backlog_why denies the rest
)
SERVE_ALLOW = (  # localhost-only static serve for web-tester / ux-reviewer; pipeline.json `serve_allow` replaces it (e.g. the project's own serve command)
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
)  # changed files that make a UI check mandatory; pipeline.json `ui_paths` replaces it
OTHER_ALLOW = "ToolSearch mcp__chrome-devtools"  # allowed non-Bash tools
AGENT_TUNING_FLAGS = (  # per-session token trim: no slash commands, only the run's own MCP config, no per-machine prompt sections
    "--disable-slash-commands",
    "--strict-mcp-config",
    "--exclude-dynamic-system-prompt-sections",
)
# agents that call Skill: disabling slash commands would break it, so claude.py strips AGENT_TUNING_FLAGS for them
TUNING_EXEMPT_AGENTS = ("publisher", "pl-publisher")
# the tuning flags come BEFORE `--allowedTools`: that option takes every following word, and the Bash allow patterns that callers append must stay inside its list
PERMISSION_MODE_FLAG = "--permission-mode"  # claude option that sets the permission mode
PERMISSION_MODE_DEFAULT = "acceptEdits"  # headless agents: edits go through, other actions follow the allowlist
PERMISSION_MODE_AUTO = "auto"  # scripts/pipeline_auto.py: claude decides per action (opt-in, no allowlist prompt)
BASE_FLAGS = f"{PERMISSION_MODE_FLAG} {PERMISSION_MODE_DEFAULT} " + " ".join(AGENT_TUNING_FLAGS) + " --allowedTools Read Edit Write Grep Glob"
PROJECT_FILE = "pipeline.json"  # per-project settings file name
TEST_RUNNERS = (  # cmd_guard.py: regexes of command heads that count as a test run; pipeline.json `test_runners` replaces it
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


def session_allow(cfg=None) -> tuple[str, ...]:
    """-> the Bash allowlist a headless session gets: cfg `bash_allow` or BASH_ALLOW, then serve_allow. claude_flags and the plan check read it, so there is one list."""
    return tuple((cfg or {}).get("bash_allow") or BASH_ALLOW) + serve_allow(cfg)


def claude_flags(cfg=None) -> str:
    """-> the headless `claude -p` flag string: BASE_FLAGS, the Bash allowlist (session_allow), OTHER_ALLOW."""
    allow = session_allow(cfg)
    return f"{BASE_FLAGS} " + " ".join(f"'Bash({a})'" for a in allow) + f" {OTHER_ALLOW}"


def scratch_allow(scratch, cfg=None) -> tuple[str, ...]:
    """-> `Bash` patterns that let an agent run python script files from its own SCRATCH dir (`python3 -I <scratch>/x.py args`); () without a scratch dir or when cfg `bash_allow` replaces the allowlist. unzip/tar -x into scratch are not expressible safely (a `*` argument could add a second -d/-C), so they stay denied."""
    if not scratch or (cfg or {}).get("bash_allow"):
        return ()
    return (f"python3 -I {scratch.rstrip('/')}/*",)


def serve_allow(cfg=None) -> tuple[str, ...]:
    """-> `Bash` patterns of the localhost serve: cfg `serve_allow` or SERVE_ALLOW."""
    return tuple((cfg or {}).get("serve_allow") or SERVE_ALLOW)


def ui_paths(cfg=None) -> tuple[str, ...]:
    """-> globs of the files whose change makes the final UI check mandatory: cfg `ui_paths` or UI_PATHS."""
    return tuple((cfg or {}).get("ui_paths") or UI_PATHS)


def is_ui_path(path, cfg=None) -> bool:
    """-> True when `path` or its basename matches a ui_paths glob of cfg: the rule that makes the UI check mandatory."""
    return any(fnmatch.fnmatch(path, g) or fnmatch.fnmatch(os.path.basename(path), g) for g in ui_paths(cfg))


UX_FLOWS_KEY = "ux_flows"  # pipeline.json key: path (relative to the repo root) of the project's `steps.json` of named UI flows (ux_shots.js format plus optional `covers` globs)
WEBTEST_BATCH = 4  # UI tasks one web-tester step checks (each with all its done criteria); more UI tasks get more steps
WEBTEST_MODEL_KEY = "webtest_model"  # pipeline.json key that replaces WEBTEST_MODEL
WEBTEST_EFFORT = "medium"  # reasoning effort of the final browser check
WEBTEST_WIDTHS = "phone 390px and desktop 1280px"  # widths the browser check names in its brief
WEBTEST_STEP = "final-webtest"  # id of the first browser-check batch; later batches add WEBTEST_BATCH_SUFFIX, fix-task batches WEBTEST_FIX_SUFFIX, a re-check WEBTEST_AGAIN_SUFFIX
WEBTEST_BATCH_SUFFIX, WEBTEST_FIX_SUFFIX, WEBTEST_AGAIN_SUFFIX = "-b", "-f", "-2"
FINAL_TEST_RERUN_STEP = "final-test-rerun"  # one automatic rerun of a failed final-test when the stage head moved since that run
# pipeline.json: command that runs test files alone, `{files}` = the failing test files, packages or targets (no key: no triage, straight to the fix plan)
FINAL_FILES_CMD_KEY = "final_files_cmd"
FINALTEST_TRIAGE_STEP = "final-test-triage"  # script after a failed final-test: rerun the failing test files alone, then on the preflight head
TEST_FILE_RE = r"[\w./-]*test_\w+\.py"  # a test file path named in a failed final-test report
FLAKY_LINE = "flaky: the failing test files are green on the rerun alone"  # verdict reason of a final-test that passed on its rerun
FINAL_BASE_RED_RULE = (  # appended to the fix-plan-test prompt: a failure red on base is never left unhandled
    " Each failure red on the base too gets a fix task in this batch. If it cannot be fixed now, its task marks that test as an expected failure"
    " (unittest.expectedFailure, or pytest.mark.xfail) with the backlog id in the reason, never a plain skip (the test wrapper exits 3 on a skip),"
    " and files a backlog entry with `cs-backlog add`. Nothing is ignored."
)
FIX_WEB_STEP = "fix-plan-web"  # the fix round after a failed browser check
WEBTEST_MODEL = "sonnet"  # model of the final browser check: multi-step flows are too much for the cheapest model (pipeline.json `webtest_model` replaces it)
UX_FLOW_ACTIONS = ("click", "type", "press", "wait", "eval")  # action keys of one flow step (ux_shots.js runAction)


def ux_flows(cfg=None) -> str:
    """-> the `ux_flows` path of cfg (repo-relative), '' when none is configured."""
    return str((cfg or {}).get(UX_FLOWS_KEY) or "")


UX_EXTENSION_DIR_KEY = "ux_extension_dir"  # pipeline.json key: directory (repo-relative) of an unpacked Chrome extension that ux_shots.js loads (--load-extension); no key: no extension


def ux_extension_dir(cfg=None) -> str:
    """-> the `ux_extension_dir` of cfg (repo-relative), '' when none is configured."""
    return str((cfg or {}).get(UX_EXTENSION_DIR_KEY) or "")


WEBTEST_REQUIRES_KEY = "webtest_requires_tools"  # pipeline.json: tool-name prefixes a headless session needs for the browser check (list; [] or false = no check, the step always runs)
WEBTEST_AVAILABLE_KEY = "webtest_tools_available"  # pipeline.json: false where no browser MCP server exists for headless sessions: the browser check is then recorded as skipped (UNVERIFIED-WEB), never run
WEBTEST_TOOL_PREFIXES = ("mcp__chrome-devtools",)  # default of `webtest_requires_tools`
WEBTEST_SKIP_MARK = "UNVERIFIED-WEB"  # first word of the visible line a skipped browser check leaves in its report, the retro digest and the PR body
WEBTEST_SKIP_LINE = (
    WEBTEST_SKIP_MARK
    + ": skipped: no browser tools ({tools}) in headless sessions; the UI of tasks {ids} was not checked in a browser. Check it by hand or set `"
    + WEBTEST_AVAILABLE_KEY
    + "` true where a browser MCP exists."
)

UX_SKIP_STEP = "audit-ux"  # id of the ux audit step: on a ui stage with no ux block in AUDIT.md it is the script step that records the review skipped
UX_SKIP_LINE = (
    WEBTEST_SKIP_MARK + ": skipped: no ux block in AUDIT.md on this ui stage, so the UI was not reviewed. Add a ```ux block to AUDIT.md."
)  # the visible line that step leaves in its report; webskip.skips returns it

WEBTEST_FALLBACK_KEY = "webtest_fallback_cmd"  # pipeline.json: list of shell commands run in place of a browser check that reported BLOCKED for missing browser tools (after the UNVERIFIED-WEB skip line); [] or absent = none
WEBTEST_TOOLS_KEY = "webtest_tools_listed"  # pipeline.json: list of the tool names a headless session lists (the preflight matches them against `webtest_requires_tools`); absent = not listed, no match is made
WEBTEST_NO_TOOLS_RE = (
    r"no browser tools"  # regex (case-insensitive) a web-tester report carries when it could not run the browser check because no browser tools exist
)


def webtest_tools_missing(cfg=None, tools=None) -> list[str]:
    """-> the tool-name prefixes the browser check needs that headless sessions do not have, [] when it can run. `webtest_tools_available` false means none are there. `tools` is the session's tool list: when given, zero tools starting with a required prefix means none are there. `webtest_requires_tools` [] switches the check off."""
    cfg = cfg or {}
    req = cfg.get(WEBTEST_REQUIRES_KEY, WEBTEST_TOOL_PREFIXES)
    need = [str(x) for x in req] if isinstance(req, (list, tuple)) else []
    if cfg.get(WEBTEST_AVAILABLE_KEY, True) is False:
        return need
    if tools is None:
        tools = webtest_listed_tools(cfg)
    if tools is None or any(str(t).startswith(p) for t in tools for p in need):
        return []
    return need


def webtest_listed_tools(cfg=None) -> list[str] | None:
    """-> the tool names the owner lists for headless sessions (`webtest_tools_listed`), None when none are listed (no tool match then)."""
    listed = (cfg or {}).get(WEBTEST_TOOLS_KEY)
    return None if listed is None else [str(t) for t in listed]


def webtest_model(cfg=None) -> str:
    """-> model of the final browser check: cfg `webtest_model` or WEBTEST_MODEL."""
    return str((cfg or {}).get(WEBTEST_MODEL_KEY) or WEBTEST_MODEL)


def webtest_fallback_cmds(cfg=None) -> list[str]:
    """-> the fallback commands of a browser check that could not run ([] when cfg has none or the value is not a list)."""
    cmds = (cfg or {}).get(WEBTEST_FALLBACK_KEY) or []
    return [str(c) for c in cmds] if isinstance(cmds, (list, tuple)) else []


def test_runners(cfg=None) -> tuple[str, ...]:
    """-> regex strings for test-run command heads: cfg `test_runners` or TEST_RUNNERS."""
    return tuple((cfg or {}).get("test_runners") or TEST_RUNNERS)


DEFAULT_FLAGS = claude_flags()


def ops_flags(d=None) -> list[str]:
    """ops only: the rm pattern for cleanup under <run dir>/.work/<stage>/ (default: the process cwd)."""
    return [f"Bash(rm {d or os.getcwd()}/.work/*)"]


OPS_FLAGS = ops_flags()
READ_ONLY_FLAG = "--read-only"  # retro_numbers.py: print only, do not append lead rows to metrics.jsonl
