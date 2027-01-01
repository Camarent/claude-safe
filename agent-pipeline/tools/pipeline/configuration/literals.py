"""Constants of the tools, and the named tool settings: the limits a slow or fast project needs, the PATH of its CI and the enabled providers. Each
setting has a default; `tool_settings` of the settings (`limits.command_s` and `ci.path` of pipeline.json write there) wins over it, and env `CS_<NAME>`
over both: the driver hands its limits to its child processes that way. A bad value falls back to the default and leaves a swallowed() line on stderr."""

import functools
import os
import re
import shutil
import sys
from typing import Any

from .env import LOCAL_CONFIG_FILE, TOOL_ENV_PREFIX
from .errors import ConfigError
from .flags import PROJECT_FILE
from .layout import PLAN_FILE, TASKS_FILE
from .limits import (
    ACCEPTANCE_CMD_TIMEOUT_S,
    GATE_GROUP_MAX_WORKERS,
    GATE_TIMEOUT_S,
    LONG_CMD_TIMEOUT_S,
    MUTATION_GATE_TIMEOUT_S,
    SCRIPT_TIMEOUT_S,
    SESSION_TIMEOUT_S,
)
from .pipeline_src import PIPELINE_SRC_DIR
from .pr_gates import CI_PATH, PR_GATE_TIMEOUT_S, PROJECT_VENV_BIN, UV_BIN_ENV
from .project import project
from .project_file import ROWS, TOOL_SETTINGS_KEY
from .provider_literals import PROVIDERS, providers
from .setting_parsers import count_setting, positive, text

LP_LINE = re.compile(r"^(Code navigation:|Locating code:|Unknown location:|For `lp )")  # agent-file lines that teach lp navigation (vibe_prompt)
ASK_PATH_RE = re.compile(r"\S+\.md\b")  # a report file named in a BLOCKED ask (cli_wave_ask, feature_retro)

LSP_RUN_TIMEOUT_S = 20  # seconds one language-server command run may take (search/lsp.py)
ASK_DB_TIMEOUT_S = 60  # sqlite3 connect timeout of the ask-code index (search/ask_code.py)
SAFESHELL_TIMEOUT_S = 60  # run timeout of localmodel/safeshell.py
INDEX_DB_TIMEOUT_S = 5  # sqlite3 connect timeout of the index step (index_step.py)
SERVE_CONNECT_TIMEOUT_S = 0.5  # socket connect timeout of the servectl port wait (servectl.py)
LSP_LOCK_TIMEOUT_S = 2  # lock wait of the language-server pool shutdown (search/lsp_pool.py)
LSP_POOL_ATTEMPTS = 2  # tries one pooled op gets on a fresh client before it falls back to the one-shot path (search/lsp_pool.py)
LP_NAV_TIMEOUT_S = 30  # seconds one `lp nav def` probe of a Predicted path may take (pipeline/plan_check_task.py)
UX_PROBE_TIMEOUT_S = 2  # seconds one probe of the served ux url waits for an answer (ux_run.py)
UX_WAIT_UP_S = 30  # seconds ux_run waits, polled once a second, for the served url to answer (ux_run.py)
GIT_REMOTE = "origin"  # the remote a push or fetch names
QRUN_PREFIX = "cs-qrun -- "  # leading wrapper a gate command may carry; the final gate runs it under qrun already (audit/final_check.py)
# the brief line `turns <= N` (render_task, plan_derive.py); provider_vibe.run caps the vibe run's --max-turns at N when N is smaller than the route row
BRIEF_TURNS_RE = r"^turns <= (\d+)[ \t]*$"
INSTALLED_FOLDER = re.compile(
    r"(?<![\w.])(?:/root|~)/\.claude/([\w.-]+)((?:/[\w.-]+)*)"
)  # a folder or file of the installed pipeline home as the agent files write it (vibe_prompt.readable_paths names the real folder)
MUTATION_LABEL = "mutation"  # the label of the report line that names a mutation check: the report gate (report_preflight.py) reads it, the vibe prompt asks for it (vibe_prompt.py)
MUTATION_LINE = f"{MUTATION_LABEL}: <what was changed, or none>"  # the report line itself; its placeholder is filled in by the report
GUARD_COMMANDS = (
    "cs-cmd-guard",
    "cs-review-guard",
    "cs-write-guard",
    "cs-model-guard",
)  # hook guards settings.json runs; each must be on PATH (preflight.py, the hook's command -v)
GUARD_INSTALL_FIX = "install the guard wrappers and put them on PATH"  # fix line for a missing guard (preflight.py, settings.json hook messages)

RUFF_BASELINE_DIR = ".ruff-baseline"  # repo-relative folder: one baseline file per rule code (ruff_baseline.py)
SHARED_LIST_DIRS = (RUFF_BASELINE_DIR,)  # folders of shared list files (tasks only delete their own lines): never a path conflict, never a depends
SHARED_LIST_REWRITE_RE = r"--write\b|\bruffwrite\b"  # a task that runs this rewrites the shared lists: no exemption from path order
SHARED_LIST_REWRITE_NEGATION_RE = r"(?i)\b(never|not|no|without)\b"  # a clause that forbids the rewrite does not run it
RUFF_BASELINE_EXT = ".txt"  # suffix of a rule's baseline file: <RUFF_BASELINE_DIR>/<rule code><RUFF_BASELINE_EXT>
RUFF_BASELINE_SCAN = f"{PIPELINE_SRC_DIR}/tools"  # repo-relative tree ruff scans for the baselined rules
RUFF_BASELINE_EXCLUDE = "tests"  # ruff exclude name: test folders are not gated
RUFF_PYPROJECT = "pyproject.toml"  # the project file that holds the rule list
RUFF_TOOL_TABLE = "tool"  # pyproject.toml top-level table of the tool settings
RUFF_BASELINE_TABLE = "ruff_baseline"  # pyproject.toml [tool.ruff_baseline]: the rules the gate checks
RUFF_BASELINE_RULES_KEY = "rules"  # key of that table: rule codes or family prefixes (N matches N801, N802, ...)
RUFF_MODULE_SYMBOL = "<module>"  # symbol of a hit outside every function and class
RUFF_RUN_FLAG = "-m"  # interpreter flag: run a module (the ruff package of the current interpreter)
RUFF_MODULE = "ruff"  # module name run by RUFF_RUN_FLAG
RUFF_SUBCOMMAND = "check"  # ruff subcommand that lints and reports hits
RUFF_FORMAT_FLAG = "--output-format"  # ruff flag that picks the report format
RUFF_FORMAT_JSON = "json"  # report format ruff_baseline.py parses
RUFF_NO_CACHE_FLAG = "--no-cache"  # ruff flag: no cache read or write, so a run always reflects the tree
RUFF_EXCLUDE_FLAG = "--extend-exclude"  # ruff flag: skip the folder named by RUFF_BASELINE_EXCLUDE
RUFF_SELECT_FLAG = "--select"  # ruff flag: the rule codes or prefixes to report
RUFF_VERDICT_LABEL = "VERDICT: "  # line prefix of the check verdict ruff_baseline.py prints
RUFF_VERDICT_FAIL = "FAIL"  # verdict word when a rule has a new or gone hit
RUFF_VERDICT_DONE = "DONE"  # verdict word when every rule matches its baseline
RUFF_WROTE_LABEL = "wrote"  # first word of the line --write prints after rewriting the rule files
RUFF_CONFIG_FLAG = "--config"  # ruff flag: one inline lint option as key=value, applied to the run
RUFF_RULE_CONFIG = {  # rule code -> the inline options its ruff run passes when the rule is selected (ruff_baseline.py)
    "PLR0913": ("lint.pylint.max-args=8",),  # too-many-arguments at 8 parameters (ruff default 5)
}
NO_LIT_RULE = "no_pipeline_literals"  # rule code of the no_pipeline_literals gate: its baseline file is <RUFF_BASELINE_DIR>/<rule><RUFF_BASELINE_EXT>
NO_LIT_SCAN = f"{PIPELINE_SRC_DIR}/tools/pipeline"  # repo-relative tree the no_pipeline_literals gate scans
NO_LIT_SKIP_DIRS = ("configuration", "tests", "__pycache__")  # folder names the scan skips: the settings home holds the literals on purpose
NO_LIT_PATTERNS = (
    "master",
    "stage/",
    "/workspace",
    TASKS_FILE,
    PLAN_FILE,
)  # substrings a string constant must not hold
NO_LIT_NUMBER_KEYWORD = "timeout"  # keyword whose bare number literal is a hit (a timeout= argument)
NO_LIT_NUMBER_CALL = "sleep"  # call whose bare first number argument is a hit (time.sleep(2))


def _workers(raw):
    return count_setting(raw, 1)


# name -> (default, `tool_settings` key, parser)
_SETTINGS = {
    "CI_PATH": (CI_PATH, "ci_path", text),
    "SCRIPT_TIMEOUT_S": (SCRIPT_TIMEOUT_S, "script_timeout_s", positive),
    "SLOW_PASS_WARN_S": (GATE_TIMEOUT_S, "slow_pass_warn_s", positive),  # a passed driver-run command slower than this is a retro warning
    "ACCEPTANCE_TIMEOUT_S": (ACCEPTANCE_CMD_TIMEOUT_S, "acceptance_timeout_s", positive),
    "LONG_CMD_TIMEOUT_S": (LONG_CMD_TIMEOUT_S, "long_cmd_timeout_s", positive),
    "PR_GATE_TIMEOUT_S": (PR_GATE_TIMEOUT_S, "pr_gate_timeout_s", positive),
    "MUTATION_GATE_TIMEOUT_S": (MUTATION_GATE_TIMEOUT_S, "mutation_gate_timeout_s", positive),
    "SESSION_TIMEOUT_S": (SESSION_TIMEOUT_S, "session_timeout_s", positive),
    "GATE_GROUP_MAX_WORKERS": (GATE_GROUP_MAX_WORKERS, "gate_group_max_workers", _workers),
    "PROVIDERS": (PROVIDERS, "providers", providers),
}


def _swallow(where, exc):
    from ..util import swallowed  # lazy: pipeline.util imports this package

    swallowed(where, exc)


def ci_gate_path(repo) -> str:
    """-> the CI-like PATH of a run in REPO: the project venv bin, then the system dirs of tool setting CI_PATH. No host user dirs (they hold the cs-* tools)."""
    return os.pathsep.join([os.path.join(repo, *PROJECT_VENV_BIN), tool_setting("CI_PATH")])


def ci_gate_env(repo) -> dict[str, str]:
    """-> the env keys of a gate run in REPO: the CI-like PATH, and UV_BIN = the host's `uv` by absolute path (scripts/dev.sh runs it; the CI runner has uv on
    its PATH, the host keeps it outside the system dirs, so the PATH stays CI-like and only uv is reached by path)."""
    uv = shutil.which("uv")
    return {"PATH": ci_gate_path(repo), UV_BIN_ENV: uv or ""}  # empty when uv is missing: a stale host value must not reach dev.sh


def setting_key(name) -> str:
    """-> the `tool_settings` key of the named tool setting (a key of _SETTINGS)."""
    return _SETTINGS[name][1]


def setting_home(key) -> str:
    """-> where the owner sets the `tool_settings` KEY: its key in pipeline.json, or the file of one PC when the project file has none."""
    row = next((row.key for row in ROWS if f"{TOOL_SETTINGS_KEY}.{key}" in row.sets), None)
    return f"{row} in {PROJECT_FILE}" if row else f"{TOOL_SETTINGS_KEY}.{key} in {LOCAL_CONFIG_FILE}"


def limit_text(name, seconds) -> str:
    """-> the words of a time-out text for the limit setting NAME that cut a run after SECONDS."""
    return f"hit `{setting_key(name)}` = {seconds:g}"


@functools.cache  # one line per name and process: every read of a setting comes here
def _warn_unknown(key) -> None:
    """stderr: one line when no tool setting reads the `tool_settings` KEY: a typo there has no effect."""
    if key not in {row[1] for row in _SETTINGS.values()}:
        sys.stderr.write(f"settings: unknown name `{key}` in `{TOOL_SETTINGS_KEY}` is ignored: no tool setting has this key (configuration/literals.py)\n")


def tool_setting(name, workspace=None, cfg=None) -> Any:  # the type follows the setting: a float timeout, a path or the names of the providers
    """-> the value of the named tool setting (a key of _SETTINGS): env `CS_<NAME>` first, then `tool_settings.<key>` of the
    project at WORKSPACE (None = the cwd: tools run from the workspace root), or of the project config CFG when given,
    then the default. A value that does not parse falls back and is reported."""
    default, key, parse = _SETTINGS[name]
    if raw := os.environ.get(TOOL_ENV_PREFIX + name, "").strip():
        try:
            return parse(raw)
        except ValueError as e:
            _swallow(f"tool_setting {name} (env)", e)
    try:
        block = (project(workspace or os.getcwd()) if cfg is None else cfg).get(TOOL_SETTINGS_KEY) or {}
    except ConfigError as e:
        _swallow(f"tool_setting {name} (settings)", e)
        return default
    if not isinstance(block, dict):
        _swallow(f"tool_setting {name} (settings)", ValueError(f"`{TOOL_SETTINGS_KEY}` must be an object"))
        return default
    for written in block:
        _warn_unknown(written)
    if key in block:
        try:
            return parse(block[key])
        except ValueError as e:
            _swallow(f"tool_setting {name} (settings)", e)
    return default
