"""plan.py check, per-task part: Done-count rules.

A Done line that asks for the same test count as before must carry a number
or a commit hash. A Done line that asks for one or N commits must name the
stage branch. The phrases live in configuration DONE_COUNT. Only Done fields
are read.
"""

import os
import re

from . import task_text
from .configuration import DONE_COUNT
from .util import read_text


def _matches(patterns, text) -> bool:
    """True when any of PATTERNS matches TEXT, ignoring case."""
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns)


def check_done_counts(d, tid) -> list[str]:
    """Return `done-counts:` errors for same-count Done lines with no number or hash.

    Also return `done-commits:` errors for commit-count Done lines without the stage branch.
    """
    text = read_text(os.path.join(d, tid + ".md"))
    probs = []
    for line in task_text.field_block(text, "Done"):
        value = line.strip()
        if not value:
            continue
        if _matches(DONE_COUNT.same_count, value) and not _matches((DONE_COUNT.number, DONE_COUNT.commit_hash), value):
            probs.append(f"done-counts: {tid}: Done asks for the same test count as before with no number or commit hash: {value}")
        if _matches((DONE_COUNT.commit_count,), value) and not _matches((DONE_COUNT.stage_branch,), value):
            probs.append(f"done-commits: {tid}: Done asks for one or N commits but does not name the stage branch: {value}")
    return probs
