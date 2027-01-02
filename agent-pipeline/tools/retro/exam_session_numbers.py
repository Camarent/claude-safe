"""What the examiner sessions of a feature cost per entry, and whether the later entries of a session get less care: from their rows in metrics.jsonl."""

import collections
import statistics
from collections.abc import Iterable
from typing import Any

from pipeline.configuration import FIXES
from pipeline.configuration.exam_batches import EXAM_METRICS_KEY
from pipeline.feature_entries import entry_of_step


def _by_place(found: list[dict]) -> dict[str, dict[str, int]]:
    """-> {place in its session: how many looks reported there, and how many of them FIXES}."""
    places: dict[int, list[bool]] = {}
    for session in found:
        for place, row in enumerate(session["looks"], 1):
            if row["verdict"]:
                places.setdefault(place, []).append(row["verdict"] == FIXES)
    return {str(place): {"looks": len(hits), "fixes": sum(hits)} for place, hits in sorted(places.items())}


def _sums(found: list[dict], key: str) -> collections.Counter[str]:
    """-> {entry: the sum of KEY over every look at it in the sessions FOUND}."""
    sums: collections.Counter[str] = collections.Counter()
    for row in (row for session in found for row in session["looks"]):
        sums[entry_of_step(row["look"])] += row[key] or 0
    return sums


def numbers(sessions: Iterable[dict]) -> dict[str, Any]:
    """-> the numbers of the examiner rows among SESSIONS that name their looks (pipeline/exam_metrics.py); {} when there is none. The cost of an entry holds
    every session it was in: a rerun after a miss, a retry and the second look."""
    found = [r[EXAM_METRICS_KEY] for r in sessions if r.get(EXAM_METRICS_KEY)]
    if not found:
        return {}
    usd, spent = _sums(found, "usd"), _sums(found, "answers")
    contexts = [s["end_context"] for s in found if s["end_context"]]
    answers = [row["answers"] for s in found for row in s["looks"] if row["answers"]]
    return {
        "sessions": len(found),
        "entries": len(usd),
        "usd_per_entry": round(usd.total() / len(usd), 2),
        "usd_most": round(max(usd.values()), 2),
        "end_context_median": statistics.median(contexts) if contexts else None,
        "end_context_most": max(contexts, default=None),
        "answers_per_entry_median": statistics.median(answers) if answers else None,
        "answers_per_entry_all_looks": round(spent.total() / len(spent), 1) if spent.total() else None,
        "files_read_median": statistics.median(s["files_read"] for s in found),
        "missed": sum(len(s["missed"]) for s in found),
        "fixes_by_place": _by_place(found),
    }


def line(n: dict[str, Any]) -> str:
    """-> the numbers N as one line."""
    context = f"{n['end_context_median'] / 1000:.0f}k (most {n['end_context_most'] / 1000:.0f}k)" if n["end_context_median"] else "not known"
    places = ", ".join(f"{row['fixes']} of {row['looks']} at place {place}" for place, row in n["fixes_by_place"].items())
    return (
        f"{n['sessions']} sessions, {n['entries']} entries; ${n['usd_per_entry']:.2f} per entry with reruns (most ${n['usd_most']:.2f}); "
        f"end context {context}; "
        f"answers per entry {n['answers_per_entry_median'] or 'not known'} a look, {n['answers_per_entry_all_looks'] or 'not known'} with reruns; "
        f"files read beyond the packs {n['files_read_median']:g} per session; "
        f"{n['missed']} missed; FIXES {places or 'none'}"
    )
