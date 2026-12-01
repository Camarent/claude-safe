"""Named tool settings: the timeouts, the origin remote and the price table the tools use. Each setting has a default here; an env override
`CS_<NAME>` (numbers, and the remote name) and a pipeline.json override under `tool_settings` win over it. A bad value falls back to the default
and leaves a swallowed() line on stderr."""

import datetime
import math
import os
import re
from typing import Any

from .errors import ConfigError
from .limits import LIMIT_RECHECK_S, SCRIPT_TIMEOUT_S
from .project import project

TOOL_SETTINGS_KEY = "tool_settings"  # pipeline.json key: {setting key: value}; PROJECT_DEFAULTS holds {}
TOOL_ENV_PREFIX = "CS_"  # env override = this prefix + the setting name, e.g. CS_LSP_RUN_TIMEOUT_S

LSP_RUN_TIMEOUT_S = 20  # seconds one language-server command run may take (search/lsp.py)
ASK_DB_TIMEOUT_S = 60  # sqlite3 connect timeout of the ask-code index (search/ask_code.py)
SAFESHELL_TIMEOUT_S = 60  # default run timeout of localmodel/safeshell.py
INDEX_DB_TIMEOUT_S = 5  # sqlite3 connect timeout of the index step (index_step.py)
SERVE_CONNECT_TIMEOUT_S = 0.5  # socket connect timeout of the servectl port wait (servectl.py)
LSP_LOCK_TIMEOUT_S = 2  # lock wait of the language-server pool shutdown (search/lsp_pool.py)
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
# the price rows (USD per million tokens by model family): the default; pipeline.json `tool_settings.prices` replaces it.
# SET 2026-10-30 from the claude-api skill's cached model table (cached 2026-10-06). PRICES MUST BE RE-CHECKED against the
# published list before any number here is used for a decision: list prices change with each model release.
# Sure: input and output for every row, cache read for the two 5.5 rows that list it ($0.20).
# Assumed (not listed in the source): cache write = 1.25 x input (5-minute TTL), cache read = 0.1 x input where not listed.
# Haiku 5.5 input/output are for prompts up to 100K tokens ($0.50 / $2.50 beyond; not modelled).
# (substring of the model id, input, output, cache_read, cache_write); first match wins, so specific rows come first.
PRICES_TABLE = (
    ("opus-5-5", 4.00, 20.00, 0.20, 5.00),
    ("opus", 5.00, 25.00, 0.50, 6.25),  # opus 5 / 4.8 / 4.7 / 4.6
    ("sonnet-5", 2.00, 10.00, 0.20, 2.50),  # sonnet 5.5 and 5
    ("sonnet", 3.00, 15.00, 0.30, 3.75),  # sonnet 4.6 and older
    ("haiku-5-5", 0.10, 0.50, 0.01, 0.125),
    ("haiku", 1.00, 5.00, 0.10, 1.25),  # haiku 4.5
)
CLAUDE_PROVIDER = "claude"  # the provider every role runs on unless the router names another (providers.py)
VIBE_PROVIDER = "vibe"  # the Mistral Vibe provider (provider_vibe.py)
KNOWN_PROVIDERS = (CLAUDE_PROVIDER, VIBE_PROVIDER)  # every provider the code knows; the PROVIDERS setting enables a subset
MISTRAL_LARGE = "mistral-large-4-0"  # the model the first vibe roles run on (docs/trials/mistral-routing.md)
PROVIDERS = (CLAUDE_PROVIDER,)  # enabled providers; a route naming another one runs on the claude row; env CS_PROVIDERS is a comma list
PROVIDER_FALLBACK = ((VIBE_PROVIDER, CLAUDE_PROVIDER),)  # (provider, provider to rerun on at a usage limit or a clean failure)
PROVIDER_ROUTES = (
    # (role, tier, provider, model, reasoning, max_turns, max_price USD, time_limit s); tier None = n/a; seeded from docs/trials/mistral-routing.md
    ("dev", 2, VIBE_PROVIDER, MISTRAL_LARGE, "medium", 40, 0.50, 900),
    ("final-docs", None, VIBE_PROVIDER, MISTRAL_LARGE, "low", 25, 0.30, 600),
    ("plan-reviewer", None, VIBE_PROVIDER, MISTRAL_LARGE, "medium", 15, 0.20, 400),
    ("fix-plan", None, VIBE_PROVIDER, MISTRAL_LARGE, "medium", 30, 0.40, 900),
    ("plan-fix", None, VIBE_PROVIDER, MISTRAL_LARGE, "medium", 30, 0.40, 900),  # architect fix rounds: the fix-plan row
)
# USD per 1M tokens: (model id, input, cached, output); a model without a row is not priced (providers.py)
PROVIDER_PRICES = ((MISTRAL_LARGE, 0.70, 0.07, 2.10),)
# (model id, retirement date ISO): a route to the model on or after this date runs on the claude row; the lifecycle page is PROVIDER_LIFECYCLE_URL
PROVIDER_RETIRED = ()
PROVIDER_LIFECYCLE_URL = "https://docs.mistral.ai/getting-started/models"  # the Mistral model lifecycle page (providers.lifecycle_report)
VIBE_CMD = "vibe"  # the vibe command the adapter runs, split on spaces (provider_vibe.py)
VIBE_BACKOFF_S = 5  # seconds the vibe adapter waits before a retry (provider_vibe.py)
VIBE_RETRIES = 2  # retries of a vibe run after a transient failure (provider_vibe.py)
VIBE_MAX_PARALLEL = 2  # vibe runs at once (provider_vibe.py)
# env names a vibe run inherits from the parent; every other variable is withheld (the key sits in ~/.vibe/.env) (provider_vibe.py)
VIBE_ENV_ALLOW = ("PATH", "HOME", "LANG", "LC_ALL", "TERM", "TMPDIR")
# Claude tool name -> vibe tool name (provider_vibe.py)
VIBE_TOOL_MAP = (("Read", "read"), ("Edit", "edit"), ("Write", "write"), ("Grep", "grep"), ("Bash", "bash"))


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
        if not isinstance(row, list) or len(row) != 4 or not isinstance(row[0], str) or not row[0]:
            raise ValueError(f"not a price row [model, input, cached, output]: {row!r}")
        rows.append((row[0], *(_non_negative(x) for x in row[1:])))
    return tuple(rows)


def _positive(raw):
    """-> raw as a finite number above zero; ValueError otherwise (a bool is not a number here)."""
    if isinstance(raw, bool):
        raise ValueError(f"not a number: {raw!r}")
    try:
        value = float(raw)
    except (TypeError, ValueError) as e:
        raise ValueError(f"not a number: {raw!r}") from e
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"not a positive number: {raw!r}")
    return value


def _remote(raw):
    """-> raw as a remote name: a non-empty string without whitespace; ValueError otherwise."""
    if not isinstance(raw, str) or not re.fullmatch(r"\S+", raw):
        raise ValueError(f"not a remote name: {raw!r}")
    return raw


def _non_negative(raw):
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw) or raw < 0:
        raise ValueError(f"not a non-negative number: {raw!r}")
    return raw


def _prices(raw):
    """-> the price rows as tuples (name, input, output, cache_read, cache_write); ValueError unless a non-empty list of such rows."""
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"not a non-empty list of price rows: {raw!r}")
    rows = []
    for row in raw:
        if not isinstance(row, list) or len(row) != 5 or not isinstance(row[0], str) or not row[0]:
            raise ValueError(f"not a price row [name, input, output, cache_read, cache_write]: {row!r}")
        rows.append((row[0], *(_non_negative(x) for x in row[1:])))
    return tuple(rows)


def _text(raw):
    """-> raw as a non-empty string; ValueError otherwise."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"not a non-empty string: {raw!r}")
    return raw


def _count(raw, least):
    """-> raw as an int of at least `least` (a JSON int or an env string); ValueError otherwise (a bool is not a count)."""
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        raise ValueError(f"not a count: {raw!r}")
    try:
        value = int(raw)
    except ValueError as e:
        raise ValueError(f"not a count: {raw!r}") from e
    if value < least:
        raise ValueError(f"not a count of at least {least}: {raw!r}")
    return value


def _retries(raw):
    return _count(raw, 0)


def _max_parallel(raw):
    return _count(raw, 1)


def _providers(raw):
    """-> the enabled provider names as a tuple: a comma list (env) or a JSON list of non-empty names; ValueError otherwise."""
    names = [p.strip() for p in raw.split(",") if p.strip()] if isinstance(raw, str) else raw
    if not isinstance(names, list) or not names:
        raise ValueError(f"not a non-empty list of provider names: {raw!r}")
    return tuple(_text(p) for p in names)


def _names(raw):
    """-> the names as a tuple of non-empty strings; ValueError unless a non-empty JSON list of them."""
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"not a non-empty list of names: {raw!r}")
    return tuple(_text(n) for n in raw)


def _provider_fallback(raw):
    """-> the fallback rows as tuples (provider, fallback provider); ValueError unless a non-empty list of such pairs."""
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"not a non-empty list of fallback rows: {raw!r}")
    rows = []
    for row in raw:
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError(f"not a fallback row [provider, fallback provider]: {row!r}")
        rows.append((_text(row[0]), _text(row[1])))
    return tuple(rows)


def _provider_routes(raw):
    """-> the route rows as tuples (role, tier, provider, model, reasoning, max_turns, max_price, time_limit); ValueError unless a non-empty list of such rows."""
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"not a non-empty list of route rows: {raw!r}")
    rows = []
    for row in raw:
        if not isinstance(row, list) or len(row) != 8:
            raise ValueError(f"not a route row [role, tier, provider, model, reasoning, max_turns, max_price, time_limit]: {row!r}")
        role, tier, provider, model, reasoning, max_turns, max_price, time_limit = row
        rows.append(
            (
                _text(role),
                None if tier is None else _count(tier, 1),
                _text(provider),
                _text(model),
                _text(reasoning),
                _count(max_turns, 1),
                _positive(max_price),
                _positive(time_limit),
            )
        )
    return tuple(rows)


def _retired(raw):
    """-> the retirement rows as tuples (model id, date ISO); ValueError unless a list of [model id, ISO date] rows."""
    if not isinstance(raw, list):
        raise ValueError(f"not a list of retirement rows: {raw!r}")
    rows = []
    for row in raw:
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError(f"not a retirement row [model id, date]: {row!r}")
        try:
            datetime.date.fromisoformat(row[1])
        except (TypeError, ValueError) as e:
            raise ValueError(f"not an ISO date: {row[1]!r}") from e
        rows.append((_text(row[0]), row[1]))
    return tuple(rows)


def _url(raw):
    """-> raw as an http(s) url without whitespace; ValueError otherwise."""
    if not isinstance(raw, str) or not re.fullmatch(r"https?://\S+", raw):
        raise ValueError(f"not an http(s) url: {raw!r}")
    return raw


def _string_pairs(raw):
    """-> the pairs as tuples of two non-empty strings; ValueError unless a non-empty list of such pairs."""
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"not a non-empty list of name pairs: {raw!r}")
    rows = []
    for row in raw:
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError(f"not a name pair [from, to]: {row!r}")
        rows.append((_text(row[0]), _text(row[1])))
    return tuple(rows)


# name -> (default, pipeline.json key, parser, env override allowed)
_SETTINGS = {
    "LSP_RUN_TIMEOUT_S": (LSP_RUN_TIMEOUT_S, "lsp_run_timeout_s", _positive, True),
    "ASK_DB_TIMEOUT_S": (ASK_DB_TIMEOUT_S, "ask_db_timeout_s", _positive, True),
    "SAFESHELL_TIMEOUT_S": (SAFESHELL_TIMEOUT_S, "safeshell_timeout_s", _positive, True),
    "INDEX_DB_TIMEOUT_S": (INDEX_DB_TIMEOUT_S, "index_db_timeout_s", _positive, True),
    "SERVE_CONNECT_TIMEOUT_S": (SERVE_CONNECT_TIMEOUT_S, "serve_connect_timeout_s", _positive, True),
    "LSP_LOCK_TIMEOUT_S": (LSP_LOCK_TIMEOUT_S, "lsp_lock_timeout_s", _positive, True),
    "LP_NAV_TIMEOUT_S": (LP_NAV_TIMEOUT_S, "lp_nav_timeout_s", _positive, True),
    "UX_PROBE_TIMEOUT_S": (UX_PROBE_TIMEOUT_S, "ux_probe_timeout_s", _positive, True),
    "UX_WAIT_UP_S": (UX_WAIT_UP_S, "ux_wait_up_s", _positive, True),
    "VIBE_BAKEOFF_TIMEOUT_S": (VIBE_BAKEOFF_TIMEOUT_S, "vibe_bakeoff_timeout_s", _positive, True),
    "VIBE_BAKEOFF_SLOW_S": (VIBE_BAKEOFF_SLOW_S, "vibe_bakeoff_slow_s", _positive, True),
    "VIBE_BAKEOFF_CMD": (VIBE_BAKEOFF_CMD, "vibe_bakeoff_cmd", _command, True),
    "VIBE_BAKEOFF_PRICES": (VIBE_BAKEOFF_PRICES, "vibe_bakeoff_prices", _vibe_prices, False),
    "GIT_REMOTE": (GIT_REMOTE, "git_remote", _remote, True),
    "PRICES_TABLE": (PRICES_TABLE, "prices", _prices, False),
    "LIMIT_RECHECK_S": (LIMIT_RECHECK_S, "limit_recheck_s", _positive, True),
    "SCRIPT_TIMEOUT_S": (SCRIPT_TIMEOUT_S, "script_timeout_s", _positive, True),
    "PROVIDERS": (PROVIDERS, "providers", _providers, True),
    "PROVIDER_FALLBACK": (PROVIDER_FALLBACK, "provider_fallback", _provider_fallback, False),
    "PROVIDER_ROUTES": (PROVIDER_ROUTES, "provider_routes", _provider_routes, False),
    "PROVIDER_PRICES": (PROVIDER_PRICES, "provider_prices", _vibe_prices, False),
    "PROVIDER_RETIRED": (PROVIDER_RETIRED, "provider_retired", _retired, False),
    "PROVIDER_LIFECYCLE_URL": (PROVIDER_LIFECYCLE_URL, "provider_lifecycle_url", _url, True),
    "VIBE_CMD": (VIBE_CMD, "vibe_cmd", _command, True),
    "VIBE_BACKOFF_S": (VIBE_BACKOFF_S, "vibe_backoff_s", _positive, True),
    "VIBE_RETRIES": (VIBE_RETRIES, "vibe_retries", _retries, True),
    "VIBE_MAX_PARALLEL": (VIBE_MAX_PARALLEL, "vibe_max_parallel", _max_parallel, True),
    "VIBE_ENV_ALLOW": (VIBE_ENV_ALLOW, "vibe_env_allow", _names, False),
    "VIBE_TOOL_MAP": (VIBE_TOOL_MAP, "vibe_tool_map", _string_pairs, False),
}


def _swallow(where, exc):
    from ..util import swallowed  # lazy: pipeline.util imports this package

    swallowed(where, exc)


def tool_setting(name) -> Any:  # the type follows the setting: a float timeout, the remote str or the price tuple of _SETTINGS
    """-> the value of the named tool setting (a key of _SETTINGS): env `CS_<NAME>` first (when allowed), then pipeline.json `tool_settings.<key>` of the
    project at the cwd (tools run from the workspace root), then the default. A value that does not parse falls back and is reported."""
    default, key, parse, env_ok = _SETTINGS[name]
    if env_ok:
        raw = os.environ.get(TOOL_ENV_PREFIX + name, "").strip()
        if raw:
            try:
                return parse(raw)
            except ValueError as e:
                _swallow(f"tool_setting {name} (env)", e)
    try:
        block = project(os.getcwd()).get(TOOL_SETTINGS_KEY) or {}
    except ConfigError as e:
        _swallow(f"tool_setting {name} (pipeline.json)", e)
        return default
    if not isinstance(block, dict):
        _swallow(f"tool_setting {name} (pipeline.json)", ValueError(f"`{TOOL_SETTINGS_KEY}` must be an object"))
        return default
    if key in block:
        try:
            return parse(block[key])
        except ValueError as e:
            _swallow(f"tool_setting {name} (pipeline.json)", e)
    return default
