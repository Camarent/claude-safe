"""Plan review gap keys: the class key of each GAP line, the plan-folder history of reviews, the repeat check and the gap checklist for the next planner run.

The class keywords and the history file name come from the planning settings module."""

import json
import logging
import re
from pathlib import Path

from .configuration import (
    GAP_CHECKLIST_HEAD,
    GAP_CLASS_OTHER,
    GAP_CLASS_RULES,
    GAP_HISTORY_FILE,
    GAP_HISTORY_FIX_FIELD,
    GAP_HISTORY_GAPS_FIELD,
    GAP_HISTORY_KEYS_FIELD,
)

logger = logging.getLogger(__name__)

_CLASS_RES = tuple((key, re.compile(pattern)) for key, pattern in GAP_CLASS_RULES)


def gap_key(gap_line: str) -> str:
    """-> the class key of one GAP line: the first GAP_CLASS_RULES entry that matches it, else GAP_CLASS_OTHER."""
    for key, rx in _CLASS_RES:
        if rx.search(gap_line):
            return key
    return GAP_CLASS_OTHER


def _entries(d: str | Path) -> list[dict]:
    """-> the history lines of the plan folder `d`, oldest first; a line that is not JSON is logged and skipped."""
    path = Path(d) / GAP_HISTORY_FILE
    if not path.is_file():
        return []
    entries = []
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                logger.warning("plan gap history %s: line %d is not JSON, skipped", path, lineno)
    return entries


def record_gaps(d: str | Path, gaps: list[str]) -> None:
    """Append one history line for this review: the class key and the GAP line of each gap (an empty list records a clean review)."""
    entry = {GAP_HISTORY_KEYS_FIELD: [gap_key(g) for g in gaps], GAP_HISTORY_GAPS_FIELD: list(gaps)}
    with (Path(d) / GAP_HISTORY_FILE).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def record_fix(d: str | Path) -> None:
    """Append the line that says a fix step for the gaps of the last review starts: until the next review their repeat is not reported, since only that
    review can clear it (`plan.py check` runs inside the step)."""
    with (Path(d) / GAP_HISTORY_FILE).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({GAP_HISTORY_FIX_FIELD: True}) + "\n")


def _reviews(entries: list[dict]) -> list[dict]:
    """-> the history lines ENTRIES without the fix lines."""
    return [e for e in entries if not e.get(GAP_HISTORY_FIX_FIELD)]


def clear_history(d: str | Path) -> None:
    """Drop the history of the plan folder `d`: a new plan run is a new review cycle, so no repeat carries over from an earlier run."""
    (Path(d) / GAP_HISTORY_FILE).unlink(missing_ok=True)


def _shared(entry: dict, keys: list[str]) -> list[str]:
    """-> the sorted class keys that the history line `entry` and `keys` both hold."""
    return sorted(set(keys) & set(entry.get(GAP_HISTORY_KEYS_FIELD, [])))


REPEAT_WINDOW = 2  # a repeat needs the last two reviews


def consecutive_repeats(d: str | Path) -> list[str]:
    """-> the sorted class keys that the last two reviews both hold; [] with fewer than two reviews, and while a fix step for the last one runs."""
    entries = _entries(d)
    if entries and entries[-1].get(GAP_HISTORY_FIX_FIELD):
        return []
    entries = _reviews(entries)
    if len(entries) < REPEAT_WINDOW:
        return []
    return _shared(entries[-2], entries[-1].get(GAP_HISTORY_KEYS_FIELD, []))


def gap_checklist(d: str | Path) -> str:
    """-> the head line and the GAP lines of the last review, for the next planner run; '' when there are none."""
    entries = _reviews(_entries(d))
    gaps = entries[-1].get(GAP_HISTORY_GAPS_FIELD, []) if entries else []
    if not gaps:
        return ""
    return GAP_CHECKLIST_HEAD + "\n" + "\n".join(gaps) + "\n"
