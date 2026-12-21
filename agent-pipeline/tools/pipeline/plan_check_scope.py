"""plan.py check, per-task part: a task whose Done line bans touching tests while its Goal or another Done line asks to change them is contradictory. check_done_scope returns one `test-scope:` error per such task; the phrases live in configuration TEST_SCOPE."""

import os
import re

from . import task_text
from .configuration import TEST_SCOPE
from .util import read_text


def _matches(patterns, text) -> bool:
    """True when any of PATTERNS matches TEXT, ignoring case."""
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns)


def check_done_scope(d, tid) -> list[str]:
    """`test-scope:` error when a Done line forbids touching tests and a Goal or other Done line asks to remove, delete or edit them."""
    text = read_text(os.path.join(d, tid + ".md"))
    bans = [value for _, value in task_text.lines(text, "Done") if _matches(TEST_SCOPE.forbid, value)]
    if not bans:
        return []
    asks = [value for _, value in task_text.lines(text, "Goal", "Done") if not _matches(TEST_SCOPE.forbid, value) and _matches(TEST_SCOPE.ask, value)]
    if not asks:
        return []
    return [f"test-scope: {tid}: Done bans touching tests ({bans[0]}) while a Goal or Done line asks to change them ({asks[0]}); keep one of the two"]
