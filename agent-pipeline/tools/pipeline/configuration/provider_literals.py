"""Parsers of the provider tool settings (PROVIDERS, PROVIDER_FALLBACK, PROVIDER_ROUTES, VIBE_ENV_ALLOW names): each takes the raw
JSON or env value and returns the parsed tuple, or raises ValueError. literals.py holds the defaults and the _SETTINGS table that uses them."""

from .setting_parsers import PAIR_FIELDS, ROUTE_ROW_FIELDS, count_setting, positive, text


def providers(raw):
    """-> the enabled provider names as a tuple: a comma list (env) or a JSON list of non-empty names; ValueError otherwise."""
    names = [p.strip() for p in raw.split(",") if p.strip()] if isinstance(raw, str) else raw
    if not isinstance(names, list) or not names:
        raise ValueError(f"not a non-empty list of provider names: {raw!r}")
    return tuple(text(p) for p in names)


def names(raw):
    """-> the names as a tuple of non-empty strings; ValueError unless a non-empty JSON list of them."""
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"not a non-empty list of names: {raw!r}")
    return tuple(text(n) for n in raw)


def provider_fallback(raw):
    """-> the fallback rows as tuples (provider, fallback provider); ValueError unless a non-empty list of such pairs."""
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"not a non-empty list of fallback rows: {raw!r}")
    rows = []
    for row in raw:
        if not isinstance(row, list) or len(row) != PAIR_FIELDS:
            raise ValueError(f"not a fallback row [provider, fallback provider]: {row!r}")
        rows.append((text(row[0]), text(row[1])))
    return tuple(rows)


def provider_routes(raw):
    """-> the route rows as tuples (role, tier, provider, model, reasoning, max_turns, time_limit); ValueError unless a non-empty list of such rows.
    A row of a project that still has the removed price cap before its time limit is read without it."""
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"not a non-empty list of route rows: {raw!r}")
    rows = []
    for row in raw:
        if not isinstance(row, list) or len(row) not in (ROUTE_ROW_FIELDS, ROUTE_ROW_FIELDS + 1):
            raise ValueError(f"not a route row [role, tier, provider, model, reasoning, max_turns, time_limit]: {row!r}")
        role, tier, provider, model, reasoning, max_turns = row[: ROUTE_ROW_FIELDS - 1]
        rows.append(
            (
                text(role),
                None if tier is None else count_setting(tier, 1),
                text(provider),
                text(model),
                text(reasoning),
                count_setting(max_turns, 1),
                positive(row[-1]),
            )
        )
    return tuple(rows)
