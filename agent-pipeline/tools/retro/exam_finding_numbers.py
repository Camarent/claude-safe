"""Where the faults come from that the examiners of a feature found: the task text, a case the entry names or does not name, or the fix round."""

import collections
from collections.abc import Iterable

from pipeline.configuration.entry_flow import EXAM_CAUSE_UNKNOWN, EXAM_CAUSES, EXAM_CAUSES_EVENT_KEY
from pipeline.feature_entries import entry_of_step


def numbers(events: Iterable[dict]) -> dict[str, int]:
    """-> {cause: findings} of the examiner reports among EVENTS. A finding that a later look on its entry carries on counts once, with its first known
    cause."""
    found: dict[tuple[str, str], str] = {}
    for e in events:
        for name, cause in (e.get(EXAM_CAUSES_EVENT_KEY) or {}).items():
            key = (entry_of_step(str(e.get("task"))), name)
            if found.get(key, EXAM_CAUSE_UNKNOWN) == EXAM_CAUSE_UNKNOWN:
                found[key] = cause
    counts = collections.Counter(found.values())
    return {cause: counts[cause] for cause in (*EXAM_CAUSES, EXAM_CAUSE_UNKNOWN) if counts[cause]}
