"""Provider router: the provider and model a role runs on, read from the provider settings of configuration.literals.

route() returns the PROVIDER_ROUTES row for a role and tier. It returns the claude row instead when no row matches, when the row's
provider is not enabled in PROVIDERS, or when the row's model is retired on or before the given day. A setting that names a provider
the code does not know raises ProviderConfigError: a config error, never a silent run on claude."""

import datetime

from .configuration.literals import CLAUDE_PROVIDER, KNOWN_PROVIDERS, tool_setting

ROUTE_FIELDS = ("role", "tier", "provider", "model", "reasoning", "max_turns", "max_price", "time_limit")


class ProviderConfigError(ValueError):
    """A provider setting names a provider that is not in KNOWN_PROVIDERS."""


def _claude_row(role, tier):
    """-> the route row of a role that runs on the claude provider: no model, no limits."""
    return dict(zip(ROUTE_FIELDS, (role, tier, CLAUDE_PROVIDER, "", "", None, None, None), strict=True))


def _config():
    """-> (routes, fallback, enabled) as the settings hold them; ProviderConfigError when a route, fallback or enabled name is unknown."""
    routes = tool_setting("PROVIDER_ROUTES")
    fallback = tool_setting("PROVIDER_FALLBACK")
    enabled = tool_setting("PROVIDERS")
    names = [row[2] for row in routes] + [name for pair in fallback for name in pair] + list(enabled)
    for name in names:
        if name not in KNOWN_PROVIDERS:
            raise ProviderConfigError(f"unknown provider {name!r}: the known providers are {', '.join(KNOWN_PROVIDERS)}")
    return routes, fallback, enabled


def _retired(model, today):
    """-> True when `model` is retired on or before `today` (a datetime.date) in PROVIDER_RETIRED."""
    return any(name == model and datetime.date.fromisoformat(day) <= today for name, day in tool_setting("PROVIDER_RETIRED"))


def route(role, tier, today):
    """-> the route row (a dict keyed by ROUTE_FIELDS) that role at tier runs on, on the day `today`; the claude row when none applies."""
    routes, _, enabled = _config()
    for row in routes:
        if row[0] == role and row[1] == tier:
            if row[2] in enabled and not _retired(row[3], today):
                return dict(zip(ROUTE_FIELDS, row, strict=True))
            break
    return _claude_row(role, tier)


def fallback_provider(provider):
    """-> the provider to rerun on when `provider` hits a usage limit or fails cleanly: the second name of its PROVIDER_FALLBACK row, else the claude provider."""
    _, fallback, _ = _config()
    for src, dst in fallback:
        if src == provider:
            return dst
    return CLAUDE_PROVIDER
