"""The shape of a status block mark: what a dict or list mark must hold so that its readers can index it."""

import re
from collections.abc import Callable, Mapping
from typing import Any

from .configuration.entry_flow import EXCUSED_ENTRY, EXCUSED_NONE
from .configuration.handoff import HANDOFF_KEY, HANDOFF_LINE_CHARS, HANDOFF_MAX_LINES, HANDOFF_NONE
from .configuration.review_ready import CLAIM_LABEL_PATTERN, CLAIMS_KEY, STILL_USED_KEY
from .configuration.status_marks import (
    EARLIER_ANSWERS,
    ESCALATE_KINDS,
    FINDING_ID_KEY,
    MANUAL_ANSWERS,
    MARK_CRITERIA_CHANGED,
    MARK_DROPPED,
    MARK_EARLIER,
    MARK_ESCALATE_KIND,
    MARK_EXCUSED,
    MARK_GATE,
    MARK_MANUAL,
    MARK_PLAN_GAP,
)


def _is_manual_row(row: object) -> bool:
    """-> True for one answer of an acceptance reviewer: the item number, a word of MANUAL_ANSWERS and its evidence."""
    if not isinstance(row, dict) or not isinstance(row.get("item"), int) or isinstance(row["item"], bool):
        return False
    return row.get("answer") in MANUAL_ANSWERS and isinstance(row.get("evidence"), str) and bool(row["evidence"].strip())


def _is_answer_row(row: object, words: tuple[str, ...] = ()) -> bool:
    """-> True for one answer to a finding: its id, a reason and, when WORDS are given, one of them as the answer."""
    if not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key].strip() for key in (FINDING_ID_KEY, "reason")):
        return False
    return not words or row.get("answer") in words


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_excused_row(row: object) -> bool:
    """-> True for one behaviour that was seen and left: what it does, why, and what it goes against."""
    if not isinstance(row, dict) or not all(_is_text(row.get(key)) for key in ("does", "because", "against")):
        return False
    return row["against"] in (EXCUSED_NONE, EXCUSED_ENTRY) or re.fullmatch(CLAIM_LABEL_PATTERN, row["against"]) is not None


def _is_claim(value: object) -> bool:
    """-> True for the answer to one claim: a text or a list of texts."""
    return _is_text(value) or (isinstance(value, list) and bool(value) and all(map(_is_text, value)))


def _is_handoff(value: object) -> bool:
    """-> True for a handoff note: the word HANDOFF_NONE, or a short list of short lines."""
    if isinstance(value, str):
        return value.strip().lower() == HANDOFF_NONE
    if not isinstance(value, list) or not 0 < len(value) <= HANDOFF_MAX_LINES:
        return False
    return all(_is_text(line) and len(line) <= HANDOFF_LINE_CHARS and len(line.strip().splitlines()) == 1 for line in value)


def _has_texts(value: Mapping[str, object], *keys: str) -> bool:
    return all(isinstance(value.get(key), str) for key in keys)


SHAPES: dict[str, Callable[[Any], bool]] = {
    MARK_PLAN_GAP: lambda value: value == {} or _has_texts(value, "cause", "text"),
    MARK_GATE: lambda value: _has_texts(value, "kind", "why"),
    MARK_MANUAL: lambda value: all(map(_is_manual_row, value)),
    MARK_EARLIER: lambda value: all(_is_answer_row(row, EARLIER_ANSWERS) for row in value),
    MARK_DROPPED: lambda value: all(map(_is_answer_row, value)),
    MARK_CRITERIA_CHANGED: lambda value: all(map(_is_answer_row, value)),
    MARK_EXCUSED: lambda value: all(map(_is_excused_row, value)),
    MARK_ESCALATE_KIND: lambda value: value in ESCALATE_KINDS,
    CLAIMS_KEY: lambda value: all(map(_is_claim, value.values())),
    STILL_USED_KEY: lambda value: all(map(_is_text, value.values())),
    HANDOFF_KEY: _is_handoff,
}


def mark_shape_ok(key: str, value: object) -> bool:
    """True when the mark KEY, of the right type, has the shape its readers index (SHAPES); a mark without an entry there has none to keep."""
    shape = SHAPES.get(key)
    return shape is None or shape(value)
