"""Value checks shared by the named tool settings (literals.py and provider_literals.py): each takes a raw JSON or env value and returns it parsed, or raises ValueError."""

import math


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


def _non_negative(raw):
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw) or raw < 0:
        raise ValueError(f"not a non-negative number: {raw!r}")
    return raw


def _text(raw):
    """-> raw as a non-empty string; ValueError otherwise."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"not a non-empty string: {raw!r}")
    return raw


def count_setting(raw, least):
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
