"""How deep a backlog entry would have to be examined, by facts a script can read. Recorded only: every entry is examined in full, and the class stands
beside the result of its first look until enough of them show whether a light one may be examined less (retro/exam_triage_numbers.py)."""

import re
from collections.abc import Sequence

from .claim_map import labels, merged
from .configuration.exam_batches import (
    TRIAGE_CLASS,
    TRIAGE_CRITERIA,
    TRIAGE_DEEP,
    TRIAGE_DEEP_LINES,
    TRIAGE_DEEP_TASKS,
    TRIAGE_EXCUSED,
    TRIAGE_FACTS,
    TRIAGE_LIGHT,
    TRIAGE_LINES,
    TRIAGE_OPEN,
    TRIAGE_SIZE,
    TRIAGE_TASKS,
    TRIAGE_UNKNOWN,
    TRIAGE_UNPROVED,
)
from .configuration.review_ready import CLAIM_NO_TEST_PATTERN
from .exam_tasks import EntryTask, code_patches, is_test
from .task_text import done_block


def _tested(answer: str | list[str] | None) -> bool:
    """-> True when the claim ANSWER names a test."""
    given = [answer] if isinstance(answer, str) else answer or []
    return any(not re.match(CLAIM_NO_TEST_PATTERN, text.strip(), re.I) for text in given)


def unproved(cfg, tasks: Sequence[EntryTask]) -> list[str]:
    """-> the done criteria of TASKS for which no report of the dev or the reviewer names a test, `task-2/C3`. A Done text without labels counts as one
    criterion, open when the task changed code and no test."""
    found = []
    for task in tasks:
        answers = {**merged(task.dev), **merged(task.review)}
        named = labels(task.text)
        found += [f"{task.ref}/{label}" for label in named if not _tested(answers.get(label))]
        if not named and done_block(task.text) and code_patches(cfg, [task]) and not any(is_test(p.name) for p in task.patches):
            found.append(f"{task.ref}/Done")
    return found


def triage(cfg, tasks: Sequence[EntryTask], criteria_changed: bool, excused: bool) -> dict:
    """-> the triage row of the entry of TASKS: its class, the facts that make it deep, and the numbers behind them."""
    lines = sum(len(p.lines()) for p in code_patches(cfg, tasks))
    still = unproved(cfg, tasks)
    facts = {
        TRIAGE_SIZE: len(tasks) >= TRIAGE_DEEP_TASKS or lines >= TRIAGE_DEEP_LINES,
        TRIAGE_CRITERIA: criteria_changed,
        TRIAGE_EXCUSED: excused,
        TRIAGE_UNPROVED: bool(still),
        TRIAGE_UNKNOWN: not tasks,
    }
    named = [name for name, holds in facts.items() if holds]
    return {TRIAGE_CLASS: TRIAGE_DEEP if named else TRIAGE_LIGHT, TRIAGE_FACTS: named, TRIAGE_TASKS: len(tasks), TRIAGE_LINES: lines, TRIAGE_OPEN: still}
