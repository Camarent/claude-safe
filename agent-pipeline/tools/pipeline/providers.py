"""Provider router: the provider and model a role runs on, read from the provider settings of configuration.literals.

route() returns the PROVIDER_ROUTES row for a role and tier. It returns the claude row instead when no row matches, when the row's
provider is not enabled in PROVIDERS. A setting that names a provider
the code does not know raises ProviderConfigError: a config error, never a silent run on claude."""

from .configuration import CLAUDE_PROVIDER, KNOWN_PROVIDERS, PROVIDER_FALLBACK, PROVIDER_ROUTES
from .configuration.event_causes import KIND_FIX_PLAN
from .configuration.literals import tool_setting
from .configuration.models import MODEL_OPUS, MODEL_SONNET
from .configuration.verdicts import ARCHITECT, DEV, DOCS_WRITER, FINAL_DOCS, FIX_PLAN, PLAN_REVIEWER
from .steps_fields import step_kind

ROUTE_FIELDS = ("role", "tier", "provider", "model", "reasoning", "max_turns", "time_limit")


class ProviderConfigError(ValueError):
    """A provider setting names a provider that is not in KNOWN_PROVIDERS."""


def claude_row(role, tier):
    """-> the route row of a role that runs on the claude provider: no model, no limits."""
    return dict(zip(ROUTE_FIELDS, (role, tier, CLAUDE_PROVIDER, "", "", None, None), strict=True))


def _config():
    """-> (routes, fallback, enabled) as the settings hold them; ProviderConfigError when a route, fallback or enabled name is unknown."""
    routes = PROVIDER_ROUTES
    fallback = PROVIDER_FALLBACK
    enabled = tool_setting("PROVIDERS")
    names = [row[2] for row in routes] + [name for pair in fallback for name in pair] + list(enabled)
    for name in names:
        if name not in KNOWN_PROVIDERS:
            raise ProviderConfigError(f"unknown provider {name!r}: the known providers are {', '.join(KNOWN_PROVIDERS)}")
    return routes, fallback, enabled


def route(role, tier):
    """-> the route row (a dict keyed by ROUTE_FIELDS) that role at tier runs on; the claude row when none applies."""
    routes, _, enabled = _config()
    for row in routes:
        if row[0] == role and row[1] == tier:
            if row[2] in enabled:
                return dict(zip(ROUTE_FIELDS, row, strict=True))
            break
    return claude_row(role, tier)


def route_of(d):
    """-> (role, tier) the session of dispatch d runs under. A Haiku dev is tier 1, which has no route row, so it stays on claude;
    a Sonnet dev (an E1 step) is tier 2, the dev route row that takes over. Docs, plan review and fix-plan architect steps have
    no tier. (None, None) for every other dispatch: reviewers, auditors and the other architects keep the claude path, and so does a fix plan on
    Opus, the run after its routed model failed."""
    agent = d["agent"]
    if agent == DEV:
        return DEV, (2 if d.get("model") == MODEL_SONNET else 1)
    if agent == DOCS_WRITER:
        return FINAL_DOCS, None
    if agent == PLAN_REVIEWER:
        return PLAN_REVIEWER, None
    if agent == ARCHITECT and step_kind(d) == KIND_FIX_PLAN and d.get("model") != MODEL_OPUS:
        return FIX_PLAN, None
    return None, None


def fallback_provider(provider):
    """-> the provider to rerun on when `provider` hits a usage limit or fails cleanly: the second name of its PROVIDER_FALLBACK row, else the claude provider."""
    _, fallback, _ = _config()
    for src, dst in fallback:
        if src == provider:
            return dst
    return CLAUDE_PROVIDER


def fallback_route(role, tier, provider):
    """-> the route row that ROLE at TIER reruns on when a session on PROVIDER hits a usage limit: the row of the fallback provider
    (fallback_provider) when that provider is enabled, not the claude provider, and has a row for the role at the tier; else None."""
    if role is None:
        return None
    routes, _, enabled = _config()
    target = fallback_provider(provider)
    if target == CLAUDE_PROVIDER or target not in enabled:
        return None
    for row in routes:
        if row[0] == role and row[1] == tier and row[2] == target:
            return dict(zip(ROUTE_FIELDS, row, strict=True))
    return None
