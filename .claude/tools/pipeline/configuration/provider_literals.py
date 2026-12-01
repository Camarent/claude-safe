"""Parsers of the provider tool settings (PROVIDERS, PROVIDER_FALLBACK, PROVIDER_ROUTES, PROVIDER_RETIRED, VIBE_ENV_ALLOW names): each takes the raw
JSON or env value and returns the parsed tuple, or raises ValueError. literals.py holds the defaults and the _SETTINGS table that uses them."""

import datetime

from .setting_parsers import _count, _positive, _text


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
