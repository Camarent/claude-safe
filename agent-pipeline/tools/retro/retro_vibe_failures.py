"""Vibe failures of a batch for the retro: one line per clean vibe failure that reran on claude, with its dispatch, cause and time lost, then the total.

Used by feature_retro.py (every phase of a feature) and retro_numbers.py (one stage's orch.jsonl)."""

from pipeline import provider_vibe
from pipeline.configuration import EV_PROVIDER_FALLBACK, VIBE_PROVIDER
from pipeline.util import read_jsonl

ERROR_SHOWN = 120  # chars of the error text a failure line shows
KNOWN_KINDS = frozenset([kind for _, kind in provider_vibe.FAIL_KIND_PREFIXES] + [provider_vibe.FAIL_KIND_OTHER])


def _events(orch_paths):
    """-> the provider_fallback events of the vibe provider in the orch.jsonl files."""
    return [
        r
        for path in orch_paths
        for r in read_jsonl(path, quiet=True, errors="replace")
        if r.get("ev") == EV_PROVIDER_FALLBACK and r.get("provider") == VIBE_PROVIDER
    ]


def _cause(r):
    """-> the cause of one failure: its kind when provider_vibe names it, else `unknown`; then its short error text."""
    kind = str(r.get("kind") or "")
    error = " ".join(str(r.get("error") or "").split())[:ERROR_SHOWN]
    name = kind if kind in KNOWN_KINDS else "unknown"
    return f"{name}: {error}" if error else name


def _seconds(r):
    """-> the time lost of one failure in seconds (0 when the event has none)."""
    return float(r.get("seconds") or 0)


def section(orch_paths):
    """-> the `Vibe failures` retro section for the orch.jsonl files: one line per failure, then the total time lost; `none` when no vibe failure."""
    events = _events(orch_paths)
    body = [f"- vibe failure {r.get('dispatch', '?')}, role {r.get('role', '?')}: cause {_cause(r)}, time lost {_seconds(r):.1f}s" for r in events]
    body.append(f"- vibe failures: {len(events)}, time lost {sum(_seconds(r) for r in events):.1f}s" if events else "- vibe failures: none")
    return ["", "## Vibe failures (script)", *body]
