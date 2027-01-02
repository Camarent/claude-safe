"""Every value that belongs to a provider of models and not to a project: the providers and their routes, model names, prices, the limits of a provider's
command and the rules of a usage-limit wait. pipeline.json sets none of them. One switch is open on a host: env `CS_PROVIDERS` names the enabled providers."""

from .setting_parsers import text

COMMIT_TRAILER = "Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>"  # the last line of each commit message commit.py writes

LIMIT_RECHECK_S = 900  # a usage-limit wait runs in slices of this many seconds; the session re-reads the clock after each slice
LIMIT_PROBE_TIMEOUT_S = 120  # the probe of a usage-limit wait (claude.limit_probe): one short claude run that must answer within this many seconds
LIMIT_PROBE_PROMPT = "Reply with the word ok."  # the probe's prompt: a one-turn claude run without tools

# the price rows (USD per million tokens by model family)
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
KNOWN_PROVIDERS = (CLAUDE_PROVIDER, VIBE_PROVIDER)  # every provider the code knows; PROVIDERS enables a subset
PROVIDER_API_HOSTS = {VIBE_PROVIDER: ("api.mistral.ai",)}  # the hosts a sandboxed session of a provider reaches, on port 443; no other (net_filter.py)
MISTRAL_LARGE = "mistral-large-4-0"
MISTRAL_FLASH = "mistral-5-flash"  # alias of mistral-5-0-flash, built for agentic and coding work
MISTRAL_NANO = "mistral-5-nano"  # alias of mistral-5-0-nano, for high volume; no route runs on it
GLM_FLASH = "zai-glm-5-3-flash"  # no route runs on it
# the pipeline's thinking levels, lowest first (the reasoning column of a route)
VIBE_THINKING_LEVELS = ("low", "medium", "high", "max")
# (model id, the levels the model accepts). A level it refuses is sent as the nearest accepted one above, else below (provider_vibe.sent_thinking);
# an empty tuple sends no level; a model without a row gets the level unchanged. Measured 2027-01-02: these refuse 'medium', mistral-large-4-0 takes it
VIBE_MODEL_THINKING = (
    (MISTRAL_FLASH, ("low", "high", "max")),
    (MISTRAL_NANO, ("low", "high", "max")),
    (GLM_FLASH, ("low", "high", "max")),
)
# enabled providers (owner decision 2026-12-01: Mistral runs the routed roles); only the routed session (routed_session.py) reads it; a route
# naming a disabled one runs on the claude row; env CS_PROVIDERS is a comma list, CS_PROVIDERS=claude turns Mistral off
PROVIDERS = (
    CLAUDE_PROVIDER,
    VIBE_PROVIDER,
)
PROVIDER_FALLBACK = (
    (VIBE_PROVIDER, CLAUDE_PROVIDER),
    (CLAUDE_PROVIDER, VIBE_PROVIDER),
)  # (provider, provider to rerun on at a usage limit or a clean failure): a Claude usage limit reruns the routed role on Mistral instead of waiting
PROVIDER_ROUTES = (
    # (role, tier, provider, model, reasoning, max_turns, time_limit s); tier None = n/a. The turn caps are twice those of the runs measured up to
    # 2027-01-01: 38 of 651 good dev runs ended at the old cap of 60, and after a capped run claude needed 28 (dev) to 53 (architect) more turns.
    # A turn takes 6 to 7 s, so a cap is reached within its time_limit.
    ("dev", 2, VIBE_PROVIDER, MISTRAL_FLASH, "medium", 120, 1500),
    ("final-docs", None, VIBE_PROVIDER, MISTRAL_LARGE, "low", 140, 1500),
    ("plan-reviewer", None, VIBE_PROVIDER, MISTRAL_LARGE, "medium", 50, 600),
    ("fix-plan", None, VIBE_PROVIDER, MISTRAL_LARGE, "medium", 90, 1500),
    ("plan-fix", None, VIBE_PROVIDER, MISTRAL_LARGE, "medium", 90, 1500),  # architect fix rounds: the fix-plan row
)
# USD per 1M tokens: (model id, input, cached, output); a model without a row is not priced (providers.py)
# the three rows are from Mistral's price list, read 2027-01-01
PROVIDER_PRICES = (
    (MISTRAL_LARGE, 0.70, 0.07, 2.10),
    (MISTRAL_FLASH, 0.21, 0.025, 0.60),
    (MISTRAL_NANO, 0.105, 0.0125, 0.30),
)
PROVIDER_PAUSE_FILE = "provider-limit.json"  # in the work folder of a feature: until when the usage of a provider is used up (provider_pause.py)
PROVIDER_PAUSE_S = 3600  # seconds a provider at its usage limit is skipped when its error names no reset time
VIBE_CMD = "vibe"  # the vibe command the adapter runs, split on spaces (provider_vibe.py)
VIBE_BACKOFF_S = 5  # seconds the vibe adapter waits before a retry (provider_vibe.py)
VIBE_RETRIES = 2  # retries of a vibe run after a transient failure (provider_vibe.py)
VIBE_MAX_PARALLEL = 2  # vibe runs at once (provider_vibe.py)
# seconds a vibe run may take in all (retries and backoff included): killed at the cap, its role reruns on claude. Keep it above every route
# time_limit (1500 s for dev): vibe stops itself at that limit and keeps its partial work, a kill at the cap loses it (provider_vibe.py)
VIBE_TIME_CAP_S = 1800
# tool calls the run was refused (the guard hook denied them, or they needed an approval a headless run cannot give): after this many the run stops
# with a BLOCKED answer and reruns on claude (vibe_confine.py, provider_vibe.py); 0 = never stop
VIBE_MAX_DENIALS = 5
# the journal notice Vibe writes when a pre_llm hook denies a model call; the rest is the hook's reason, the answer of the run (provider_vibe.py)
VIBE_STOP_NOTICE = "Stopped the turn: "
VIBE_BLOCKED_MARK = "vibe blocked"  # the first words of the answer a stopped run prints: provider_vibe.py reads it as a clean failure
# the error of a run that ended with no answer (the turn cap): provider_vibe.py writes it, routed_session.py escalates it
VIBE_TURN_CAP_MARK = "vibe ended without a final answer"
# the end of the warning a vibe session gets from TURN_WARN_SHARE of its turn cap on, in the output of each tool call (vibe_confine.py)
VIBE_TURN_WARN_TEXT = "Commit finished work first if the assignment asks for a commit. Name in the report what is not done or not run."
# the error texts of Vibe 3.2.10 for a plan that is used up, a spending limit, no credit or no plan (HTTP 402; a 403 only when it speaks of a quota).
# "Rate limit exceeded" is none of them: that one is retried
VIBE_USAGE_LIMIT_RE = (
    r"\b402\b|payment (?:required|failure)|usage[_ ]limit|billing_|out of (?:vibe allowance|usage|credits?)\b|no credit left|budget exhausted"
    r"|vibe limit reached|used your included|usage is used up|spending limit|needs? a (?:subscription|plan)\b|(?<!disk )quota"
)
VIBE_USAGE_LIMIT_MARK = "vibe usage limit:"  # the first words of the error of such a run
# the path rule of the vibe prompt and of the planning brief (vibe_prompt.py, plan_run.py)
VIBE_PATH_RULE = (
    "Write absolute paths in every command and file argument, never a shell variable (`$WT`) or `~`: the guard cannot expand them, so the call is refused. "
    "On a refusal, retry once with the example path the refusal message gives."
)
# env names a vibe run inherits from the parent; every other variable is withheld (the key sits in ~/.vibe/.env) (provider_vibe.py)
VIBE_ENV_ALLOW = ("PATH", "HOME", "LANG", "LC_ALL", "TERM", "TMPDIR")
# Claude tool name -> vibe tool name (provider_vibe.py). No Grep: Vibe has no grep tool, its sessions search through bash
VIBE_TOOL_MAP = (("Read", "read_file"), ("Edit", "edit"), ("Write", "write_file"), ("Bash", "bash"))

# the bake-off of vibe models (localmodel/vibe_bakeoff.py)
VIBE_BAKEOFF_TIMEOUT_S = 900  # seconds one vibe run of the bake-off may take (localmodel/vibe_bakeoff.py)
VIBE_BAKEOFF_SLOW_S = 300  # seconds after which a bake-off run counts as slow (localmodel/vibe_bakeoff.py)
# USD per 1M tokens of the bake-off models: (model id, input, cached, output); a model without a row costs 0.0 (localmodel/vibe_bakeoff.py)
VIBE_BAKEOFF_PRICES = (
    *PROVIDER_PRICES,
    ("zai-glm-5-3", 1.40, 0.14, 4.40),
    ("deepseek-v4-1-flash-1017", 0.30, 0.007, 1.20),
)


def providers(raw):
    """-> the enabled provider names as a tuple: a comma list (env) or a JSON list of non-empty names; ValueError otherwise."""
    names = [p.strip() for p in raw.split(",") if p.strip()] if isinstance(raw, str) else raw
    if not isinstance(names, list) or not names:
        raise ValueError(f"not a non-empty list of provider names: {raw!r}")
    return tuple(text(p) for p in names)
