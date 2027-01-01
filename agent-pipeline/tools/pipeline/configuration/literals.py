"""Named tool settings: the timeouts, the origin remote and the price table the tools use. Each setting has a default here; an env override
`CS_<NAME>` (numbers, and the remote name) and a pipeline.json override under `tool_settings` win over it. A bad value falls back to the default
and leaves a swallowed() line on stderr."""

import functools
import os
import re
import shutil
import sys
from typing import Any

from .env import TOOL_ENV_PREFIX
from .errors import ConfigError
from .gate_runs import TEST_WORKER_MB
from .layout import PLAN_FILE, TASKS_FILE
from .limits import (
    ACCEPTANCE_CMD_TIMEOUT_S,
    GATE_FREE_ROUNDS,
    GATE_GROUP_MAX_WORKERS,
    GATE_TIMEOUT_S,
    HEARTBEAT_S,
    LIMIT_PROBE_PROMPT,
    LIMIT_PROBE_TIMEOUT_S,
    LIMIT_RECHECK_S,
    LONG_CMD_TIMEOUT_S,
    MAX_ROUNDS,
    MAX_TRIES,
    MUTATION_GATE_TIMEOUT_S,
    PREREVIEW_FREE_ROUNDS,
    RUN_MEMORY_SHARE,
    SCRIPT_TIMEOUT_S,
    SESSION_TIMEOUT_S,
)
from .overload import OVERLOAD_WAITS_S
from .pipeline_src import PIPELINE_SRC_DIR
from .pr_gates import CI_PATH, CI_PATH_LEGACY_ENV, CI_PATH_LEGACY_KEY, PR_GATE_TIMEOUT_S, PROJECT_VENV_BIN, UV_BIN_ENV
from .project import project
from .project_file import TOOL_SETTINGS_KEY
from .provider_literals import names, provider_fallback, provider_routes, providers
from .setting_parsers import PAIR_FIELDS, PRICE_ROW_FIELDS, VIBE_PRICE_ROW_FIELDS, count_setting, non_negative, positive, text

LP_LINE = re.compile(r"^(Code navigation:|Locating code:|Unknown location:|For `lp )")  # agent-file lines that teach lp navigation (vibe_prompt)
ASK_PATH_RE = re.compile(r"\S+\.md\b")  # a report file named in a BLOCKED ask (cli_wave_ask, feature_retro)

LSP_RUN_TIMEOUT_S = 20  # seconds one language-server command run may take (search/lsp.py)
ASK_DB_TIMEOUT_S = 60  # sqlite3 connect timeout of the ask-code index (search/ask_code.py)
SAFESHELL_TIMEOUT_S = 60  # default run timeout of localmodel/safeshell.py
INDEX_DB_TIMEOUT_S = 5  # sqlite3 connect timeout of the index step (index_step.py)
SERVE_CONNECT_TIMEOUT_S = 0.5  # socket connect timeout of the servectl port wait (servectl.py)
LSP_LOCK_TIMEOUT_S = 2  # lock wait of the language-server pool shutdown (search/lsp_pool.py)
LSP_POOL_ATTEMPTS = 2  # tries one pooled op gets on a fresh client before it falls back to the one-shot path (search/lsp_pool.py)
LP_NAV_TIMEOUT_S = 30  # seconds one `lp nav def` probe of a Predicted path may take (pipeline/plan_check_task.py)
UX_PROBE_TIMEOUT_S = 2  # seconds one probe of the served ux url waits for an answer (ux_run.py)
UX_WAIT_UP_S = 30  # seconds ux_run waits, polled once a second, for the served url to answer (ux_run.py)
VIBE_BAKEOFF_TIMEOUT_S = 900  # seconds one vibe run of the bake-off may take (localmodel/vibe_bakeoff.py)
VIBE_BAKEOFF_SLOW_S = 300  # seconds after which a bake-off run counts as slow (localmodel/vibe_bakeoff.py)
VIBE_BAKEOFF_CMD = "vibe"  # the vibe command the bake-off runs, split on spaces (localmodel/vibe_bakeoff.py)
# USD per 1M tokens of the bake-off models: (model id, input, cached, output); a model without a row costs 0.0 (localmodel/vibe_bakeoff.py)
VIBE_BAKEOFF_PRICES = (
    ("mistral-large-4-0", 0.70, 0.07, 2.10),
    ("zai-glm-5-3", 1.40, 0.14, 4.40),
    ("deepseek-v4-1-flash-1017", 0.30, 0.007, 1.20),
)
GIT_REMOTE = "origin"  # the remote a push or fetch names by default
QRUN_PREFIX = "cs-qrun -- "  # leading wrapper a gate command may carry; the final gate runs it under qrun already (audit/final_check.py)
# the price rows (USD per million tokens by model family): the default; pipeline.json `tool_settings.prices` replaces it.
# SET 2026-10-30 from the claude-api skill's cached model table (cached 2026-10-06). PRICES MUST BE RE-CHECKED against the
# published list before any number here is used for a decision: list prices change with each model release.
# Sure: input and output for every row, cache read for the two 5.5 rows that list it ($0.20).
# Assumed (not listed in the source): cache write = 1.25 x input (5-minute TTL), cache read = 0.1 x input where not listed.
# Haiku 5.5 input/output are for prompts up to 100K tokens ($0.50 / $2.50 beyond; not modelled).
# (substring of the model id, input, output, cache_read, cache_write); first match wins, so specific rows come first.
PRICES_TABLE = (
    ("opus-5-6", 4.00, 20.00, 0.20, 5.00),
    ("opus-5-5", 4.00, 20.00, 0.20, 5.00),
    ("opus", 5.00, 25.00, 0.50, 6.25),  # opus 5 / 4.8 / 4.7 / 4.6
    ("sonnet-5-6", 2.00, 10.00, 0.10, 2.50),
    ("sonnet-5-5", 2.00, 10.00, 0.10, 2.50),
    ("sonnet-5", 2.00, 10.00, 0.20, 2.50),
    ("sonnet", 3.00, 15.00, 0.30, 3.75),  # sonnet 4.6 and older
    ("haiku-5-5", 0.10, 0.50, 0.01, 0.125),
    ("haiku", 1.00, 5.00, 0.10, 1.25),  # haiku 4.5
)
CLAUDE_PROVIDER = "claude"  # the provider every role runs on unless the router names another (providers.py)
VIBE_PROVIDER = "vibe"  # the Mistral Vibe provider (provider_vibe.py)
KNOWN_PROVIDERS = (CLAUDE_PROVIDER, VIBE_PROVIDER)  # every provider the code knows; the PROVIDERS setting enables a subset
PROVIDER_API_HOSTS = {VIBE_PROVIDER: ("api.mistral.ai",)}  # the hosts a sandboxed session of a provider reaches, on port 443; no other (net_filter.py)
MISTRAL_LARGE = "mistral-large-4-0"  # the model the first vibe roles run on
PROVIDERS = (
    CLAUDE_PROVIDER,
    VIBE_PROVIDER,
)  # enabled providers (owner decision 2026-12-01: Mistral Large 4 runs the routed roles); only the routed session (routed_session.py) reads it; a route naming a disabled one runs on the claude row; env CS_PROVIDERS is a comma list, CS_PROVIDERS=claude turns Mistral off
PROVIDER_FALLBACK = (
    (VIBE_PROVIDER, CLAUDE_PROVIDER),
    (CLAUDE_PROVIDER, VIBE_PROVIDER),
)  # (provider, provider to rerun on at a usage limit or a clean failure): a Claude usage limit reruns the routed role on Mistral instead of waiting
PROVIDER_ROUTES = (
    # (role, tier, provider, model, reasoning, max_turns, time_limit s); tier None = n/a
    ("dev", 2, VIBE_PROVIDER, MISTRAL_LARGE, "medium", 60, 1500),
    ("final-docs", None, VIBE_PROVIDER, MISTRAL_LARGE, "low", 70, 1500),
    ("plan-reviewer", None, VIBE_PROVIDER, MISTRAL_LARGE, "medium", 25, 600),
    ("fix-plan", None, VIBE_PROVIDER, MISTRAL_LARGE, "medium", 45, 1500),
    ("plan-fix", None, VIBE_PROVIDER, MISTRAL_LARGE, "medium", 45, 1500),  # architect fix rounds: the fix-plan row
)
# USD per 1M tokens: (model id, input, cached, output); a model without a row is not priced (providers.py)
PROVIDER_PRICES = ((MISTRAL_LARGE, 0.70, 0.07, 2.10),)
VIBE_CMD = "vibe"  # the vibe command the adapter runs, split on spaces (provider_vibe.py)
VIBE_BACKOFF_S = 5  # seconds the vibe adapter waits before a retry (provider_vibe.py)
VIBE_RETRIES = 2  # retries of a vibe run after a transient failure (provider_vibe.py)
VIBE_MAX_PARALLEL = 2  # vibe runs at once (provider_vibe.py)
VIBE_TIME_CAP_S = 1800  # seconds a vibe run may take in all (retries and backoff included): killed at the cap, its role reruns on claude. Keep it above every route time_limit (1500 s for dev): vibe stops itself at that limit and keeps its partial work, a kill at the cap loses it (provider_vibe.py)
VIBE_MAX_DENIALS = 5  # tool calls the run was refused (the guard hook denied them, or they needed an approval a headless run cannot give): after this many the run stops with a BLOCKED answer and reruns on claude (vibe_confine.py, provider_vibe.py); 0 = never stop
VIBE_STOP_NOTICE = "Stopped the turn: "  # the journal notice Vibe writes when a pre_llm hook denies a model call; the rest is the hook's reason, the answer of the run (provider_vibe.py)
VIBE_BLOCKED_MARK = "vibe blocked"  # the first words of the answer a stopped run prints: provider_vibe.py reads it as a clean failure
VIBE_TURN_CAP_MARK = "vibe ended without a final answer"  # the error of a run that ended with no answer (the turn cap): provider_vibe.py writes it, routed_session.py escalates it
# the brief line `turns <= N` (render_task, plan_derive.py); provider_vibe.run caps the vibe run's --max-turns at N when N is smaller than the route row
BRIEF_TURNS_RE = r"^turns <= (\d+)[ \t]*$"
INSTALLED_FOLDER = re.compile(
    r"(?<![\w.])(?:/root|~)/\.claude/([\w.-]+)((?:/[\w.-]+)*)"
)  # a folder or file of the installed pipeline home as the agent files write it (vibe_prompt.readable_paths names the real folder)
VIBE_PATH_RULE = "Write absolute paths in every command and file argument, never a shell variable (`$WT`) or `~`: the guard cannot expand them, so the call is refused. On a refusal, retry once with the example path the refusal message gives."  # the path rule of the vibe prompt and of the planning brief (vibe_prompt.py, plan_run.py)
MUTATION_LABEL = "mutation"  # the label of the report line that names a mutation check: the report gate (report_preflight.py) reads it, the vibe prompt asks for it (vibe_prompt.py)
MUTATION_LINE = f"{MUTATION_LABEL}: <what was changed, or none>"  # the report line itself; its placeholder is filled in by the report
# env names a vibe run inherits from the parent; every other variable is withheld (the key sits in ~/.vibe/.env) (provider_vibe.py)
VIBE_ENV_ALLOW = ("PATH", "HOME", "LANG", "LC_ALL", "TERM", "TMPDIR")
# Claude tool name -> vibe tool name (provider_vibe.py). No Grep: Vibe has no grep tool, its sessions search through bash
VIBE_TOOL_MAP = (("Read", "read_file"), ("Edit", "edit"), ("Write", "write_file"), ("Bash", "bash"))


def _command(raw: object) -> str:
    """-> raw as a command line with at least one word; ValueError otherwise."""
    if not isinstance(raw, str) or not raw.split():
        raise ValueError(f"not a command line: {raw!r}")
    return raw


def _vibe_prices(raw: object) -> tuple[tuple[str, float, float, float], ...]:
    """-> the bake-off price rows as tuples (model id, input, cached, output); ValueError unless a non-empty list of such rows."""
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"not a non-empty list of price rows: {raw!r}")
    rows = []
    for row in raw:
        if not isinstance(row, list) or len(row) != VIBE_PRICE_ROW_FIELDS or not isinstance(row[0], str) or not row[0]:
            raise ValueError(f"not a price row [model, input, cached, output]: {row!r}")
        model, price_input, price_cached, price_output = row
        rows.append((model, non_negative(price_input), non_negative(price_cached), non_negative(price_output)))
    return tuple(rows)


def _remote(raw):
    """-> raw as a remote name: a non-empty string without whitespace; ValueError otherwise."""
    if not isinstance(raw, str) or not re.fullmatch(r"\S+", raw):
        raise ValueError(f"not a remote name: {raw!r}")
    return raw


def _prices(raw):
    """-> the price rows as tuples (name, input, output, cache_read, cache_write); ValueError unless a non-empty list of such rows."""
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"not a non-empty list of price rows: {raw!r}")
    rows = []
    for row in raw:
        if not isinstance(row, list) or len(row) != PRICE_ROW_FIELDS or not isinstance(row[0], str) or not row[0]:
            raise ValueError(f"not a price row [name, input, output, cache_read, cache_write]: {row!r}")
        rows.append((row[0], *(non_negative(x) for x in row[1:])))
    return tuple(rows)


def _retries(raw):
    return count_setting(raw, 0)


def _tries(raw):
    return count_setting(raw, 1)


def _waits(raw):
    """-> a tuple of wait seconds, () = no wait; ValueError unless a list of positive numbers."""
    if not isinstance(raw, list):
        raise ValueError(f"not a list of seconds: {raw!r}")
    return tuple(positive(x) for x in raw)


def _max_parallel(raw):
    return count_setting(raw, 1)


def _string_pairs(raw):
    """-> the pairs as tuples of two non-empty strings; ValueError unless a non-empty list of such pairs."""
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"not a non-empty list of name pairs: {raw!r}")
    rows = []
    for row in raw:
        if not isinstance(row, list) or len(row) != PAIR_FIELDS:
            raise ValueError(f"not a name pair [from, to]: {row!r}")
        rows.append((text(row[0]), text(row[1])))
    return tuple(rows)


GUARD_COMMANDS = (
    "cs-cmd-guard",
    "cs-review-guard",
    "cs-write-guard",
    "cs-model-guard",
)  # hook guards settings.json runs; each must be on PATH (preflight.py, the hook's command -v)
GUARD_INSTALL_FIX = "install the guard wrappers and put them on PATH"  # fix line for a missing guard (preflight.py, settings.json hook messages)
JOB_CHECK_WHY = "job check: the job worktree check (job_check_cmd) run by script after a dev DONE; FAIL goes back to the dev"  # the `why` of the job-check dispatch (steps_review.py)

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
)  # substrings a string constant must not hold; overridable: pipeline.json `tool_settings.no_literal_patterns`
NO_LIT_NUMBER_KEYWORD = "timeout"  # keyword whose bare number literal is a hit (a timeout= argument)
NO_LIT_NUMBER_CALL = "sleep"  # call whose bare first number argument is a hit (time.sleep(2))

# name -> (default, pipeline.json key, parser, env override allowed)
_SETTINGS = {
    "LSP_RUN_TIMEOUT_S": (LSP_RUN_TIMEOUT_S, "lsp_run_timeout_s", positive, True),
    "ASK_DB_TIMEOUT_S": (ASK_DB_TIMEOUT_S, "ask_db_timeout_s", positive, True),
    "SAFESHELL_TIMEOUT_S": (SAFESHELL_TIMEOUT_S, "safeshell_timeout_s", positive, True),
    "INDEX_DB_TIMEOUT_S": (INDEX_DB_TIMEOUT_S, "index_db_timeout_s", positive, True),
    "SERVE_CONNECT_TIMEOUT_S": (SERVE_CONNECT_TIMEOUT_S, "serve_connect_timeout_s", positive, True),
    "LSP_LOCK_TIMEOUT_S": (LSP_LOCK_TIMEOUT_S, "lsp_lock_timeout_s", positive, True),
    "LP_NAV_TIMEOUT_S": (LP_NAV_TIMEOUT_S, "lp_nav_timeout_s", positive, True),
    "UX_PROBE_TIMEOUT_S": (UX_PROBE_TIMEOUT_S, "ux_probe_timeout_s", positive, True),
    "UX_WAIT_UP_S": (UX_WAIT_UP_S, "ux_wait_up_s", positive, True),
    "VIBE_BAKEOFF_TIMEOUT_S": (VIBE_BAKEOFF_TIMEOUT_S, "vibe_bakeoff_timeout_s", positive, True),
    "VIBE_BAKEOFF_SLOW_S": (VIBE_BAKEOFF_SLOW_S, "vibe_bakeoff_slow_s", positive, True),
    "VIBE_BAKEOFF_CMD": (VIBE_BAKEOFF_CMD, "vibe_bakeoff_cmd", _command, True),
    "VIBE_BAKEOFF_PRICES": (VIBE_BAKEOFF_PRICES, "vibe_bakeoff_prices", _vibe_prices, False),
    "GIT_REMOTE": (GIT_REMOTE, "git_remote", _remote, True),
    "CI_PATH": (CI_PATH, "ci_path", text, True),
    "PRICES_TABLE": (PRICES_TABLE, "prices", _prices, False),
    "LIMIT_RECHECK_S": (LIMIT_RECHECK_S, "limit_recheck_s", positive, True),
    "LIMIT_PROBE_TIMEOUT_S": (LIMIT_PROBE_TIMEOUT_S, "limit_probe_timeout_s", positive, True),
    "LIMIT_PROBE_PROMPT": (LIMIT_PROBE_PROMPT, "limit_probe_prompt", text, True),
    "RUN_MEMORY_SHARE": (RUN_MEMORY_SHARE, "run_memory_share", positive, True),
    "TEST_WORKER_MB": (TEST_WORKER_MB, "test_worker_mb", _retries, True),
    "SCRIPT_TIMEOUT_S": (SCRIPT_TIMEOUT_S, "script_timeout_s", positive, True),
    "SLOW_PASS_WARN_S": (GATE_TIMEOUT_S, "slow_pass_warn_s", positive, True),  # a passed driver-run command slower than this is a retro warning
    "ACCEPTANCE_TIMEOUT_S": (ACCEPTANCE_CMD_TIMEOUT_S, "acceptance_timeout_s", positive, True),
    "LONG_CMD_TIMEOUT_S": (LONG_CMD_TIMEOUT_S, "long_cmd_timeout_s", positive, True),
    "PR_GATE_TIMEOUT_S": (PR_GATE_TIMEOUT_S, "pr_gate_timeout_s", positive, True),
    "MUTATION_GATE_TIMEOUT_S": (MUTATION_GATE_TIMEOUT_S, "mutation_gate_timeout_s", positive, True),
    "SESSION_TIMEOUT_S": (SESSION_TIMEOUT_S, "session_timeout_s", positive, True),
    "GATE_GROUP_MAX_WORKERS": (GATE_GROUP_MAX_WORKERS, "gate_group_max_workers", _max_parallel, True),
    "MAX_TRIES": (MAX_TRIES, "max_tries", _tries, True),
    "MAX_ROUNDS": (MAX_ROUNDS, "max_rounds", _tries, True),
    "PREREVIEW_FREE_ROUNDS": (PREREVIEW_FREE_ROUNDS, "prereview_free_rounds", _tries, True),
    "GATE_FREE_ROUNDS": (GATE_FREE_ROUNDS, "gate_free_rounds", _retries, True),
    "OVERLOAD_WAITS_S": (OVERLOAD_WAITS_S, "overload_waits_s", _waits, False),
    "HEARTBEAT_S": (HEARTBEAT_S, "heartbeat_s", positive, True),
    "PROVIDERS": (PROVIDERS, "providers", providers, True),
    "PROVIDER_FALLBACK": (PROVIDER_FALLBACK, "provider_fallback", provider_fallback, False),
    "PROVIDER_ROUTES": (PROVIDER_ROUTES, "provider_routes", provider_routes, False),
    "PROVIDER_PRICES": (PROVIDER_PRICES, "provider_prices", _vibe_prices, False),
    "VIBE_CMD": (VIBE_CMD, "vibe_cmd", _command, True),
    "VIBE_BACKOFF_S": (VIBE_BACKOFF_S, "vibe_backoff_s", positive, True),
    "VIBE_RETRIES": (VIBE_RETRIES, "vibe_retries", _retries, True),
    "VIBE_MAX_PARALLEL": (VIBE_MAX_PARALLEL, "vibe_max_parallel", _max_parallel, True),
    "VIBE_TIME_CAP_S": (VIBE_TIME_CAP_S, "vibe_time_cap_s", positive, True),
    "VIBE_MAX_DENIALS": (VIBE_MAX_DENIALS, "vibe_max_denials", _retries, True),
    "VIBE_ENV_ALLOW": (VIBE_ENV_ALLOW, "vibe_env_allow", names, False),
    "VIBE_TOOL_MAP": (VIBE_TOOL_MAP, "vibe_tool_map", _string_pairs, False),
    "NO_LIT_PATTERNS": (NO_LIT_PATTERNS, "no_literal_patterns", names, False),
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
    """-> the pipeline.json `tool_settings` key of the named tool setting (a key of _SETTINGS)."""
    return _SETTINGS[name][1]


def limit_text(name, seconds) -> str:
    """-> the words of a time-out text for the limit setting NAME that cut a run after SECONDS."""
    return f"hit `{setting_key(name)}` = {seconds:g}"


@functools.cache  # one line per name and process: every read of a setting comes here
def _warn_unknown(key) -> None:
    """stderr: one line when no tool setting reads the `tool_settings` KEY: a typo there has no effect. The renamed CI_PATH_LEGACY_KEY has its own warning."""
    if key != CI_PATH_LEGACY_KEY and key not in {row[1] for row in _SETTINGS.values()}:
        sys.stderr.write(f"pipeline.json: unknown name `{key}` in `{TOOL_SETTINGS_KEY}` is ignored: no tool setting has this key (configuration/literals.py)\n")


def tool_setting(name, workspace=None, cfg=None) -> Any:  # the type follows the setting: a float timeout, the remote str or the price tuple of _SETTINGS
    """-> the value of the named tool setting (a key of _SETTINGS): env `CS_<NAME>` first (when allowed), then pipeline.json `tool_settings.<key>` of the
    project at WORKSPACE (None = the cwd: tools run from the workspace root), or of the project config CFG when given,
    then the default. A value that does not parse falls back and is reported."""
    default, key, parse, env_ok = _SETTINGS[name]
    if env_ok:
        raw = os.environ.get(TOOL_ENV_PREFIX + name, "").strip()
        if not raw and name == "CI_PATH":  # the old env name keeps working until the host renames it
            raw = os.environ.get(TOOL_ENV_PREFIX + CI_PATH_LEGACY_ENV, "").strip()
            if raw:
                sys.stderr.write(f"{TOOL_ENV_PREFIX}{CI_PATH_LEGACY_ENV} is renamed {TOOL_ENV_PREFIX}CI_PATH; set that instead\n")
        if raw:
            try:
                return parse(raw)
            except ValueError as e:
                _swallow(f"tool_setting {name} (env)", e)
    try:
        block = (project(workspace or os.getcwd()) if cfg is None else cfg).get(TOOL_SETTINGS_KEY) or {}
    except ConfigError as e:
        _swallow(f"tool_setting {name} (pipeline.json)", e)
        return default
    if not isinstance(block, dict):
        _swallow(f"tool_setting {name} (pipeline.json)", ValueError(f"`{TOOL_SETTINGS_KEY}` must be an object"))
        return default
    for written in block:
        _warn_unknown(written)
    if key in block:
        try:
            return parse(block[key])
        except ValueError as e:
            _swallow(f"tool_setting {name} (pipeline.json)", e)
    return default
