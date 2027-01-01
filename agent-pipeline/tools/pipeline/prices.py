"""Price table: USD per million tokens by model family. ledger.py and agent_cost.py use it.

The rows are PRICES_TABLE of configuration/provider_literals.py.
PRICES_DATE says when the default rows were set; PRICES MUST BE RE-CHECKED against the published list before any number here is used for a decision.
"""

from .configuration import PRICES_TABLE, PROVIDER_PRICES

PRICES_DATE = "2026-12-30"

# (substring of the model id, input, output, cache_read, cache_write); first match wins, so specific rows come first.
PRICES = PRICES_TABLE

# Fallback for ids not in the table: USD per ledger weighted unit (1000 weighted tokens), derived from ONE Opus run
# ($4.4/M input at weight 5, so 0.88 per weight point per M); a rough estimate, not a price (backlog 37).
DERIVED_USD_PER_UNIT = 0.88 / 1000.0


def lookup(model: str | None) -> dict[str, float] | None:
    """-> {input, output, cache_read, cache_write} USD per million tokens, or None for an unknown model."""
    m = (model or "").lower()
    for key, i, o, r, w in PRICES:
        if key in m:
            return {"input": i, "output": o, "cache_read": r, "cache_write": w}
    return None


def cost(model: str | None, input_tokens: float = 0, output: float = 0, cache_read: float = 0, cache_write: float = 0) -> float | None:
    """-> USD from the price table, or None when the model has no row (the caller falls back and must say so)."""
    p = lookup(model)
    if p is None:
        return None
    return (input_tokens * p["input"] + output * p["output"] + cache_read * p["cache_read"] + cache_write * p["cache_write"]) / 1e6


def vibe_cost(model: str, usage: dict) -> float:
    """-> USD of a vibe run from its token counts with PROVIDER_PRICES rows (model, input, cached, output per 1M tokens); an unpriced model costs 0.0."""
    price = next((row[1:] for row in PROVIDER_PRICES if row[0] == model), None)
    if not price:
        return 0.0
    cached = usage.get("cached_input_tokens", usage.get("cached_tokens", 0))  # the real export names it cached_input_tokens
    fresh = max(usage.get("input_tokens", 0) - cached, 0)
    p_in, p_cached, p_out = price
    return round((fresh * p_in + cached * p_cached + usage.get("output_tokens", 0) * p_out) / 1_000_000, 6)
