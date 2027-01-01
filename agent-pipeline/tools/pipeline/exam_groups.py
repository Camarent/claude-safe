"""Which looks at backlog entries share one examiner session: a budget for the context at its end decides how many, shared files decide which. Pure."""

from collections.abc import Sequence
from dataclasses import dataclass

from .configuration.exam_batches import CHARS_PER_TOKEN, EXAM_ALONE_AFTER, EXAM_BUDGET_TOKENS, EXAM_READING_TOKENS, EXAM_START_TOKENS


@dataclass(frozen=True, slots=True)
class Load:
    """One look to place: its step id, the characters it reads from its pack or brief, the files its entry changed, whether its entry is deep, and how many
    sessions left it without a report."""

    look: str
    chars: int = 0
    files: frozenset[str] = frozenset()
    deep: bool = True
    misses: int = 0

    @property
    def tokens(self) -> int:
        """-> the context this look is expected to add to its session."""
        return round(self.chars / CHARS_PER_TOKEN) + EXAM_READING_TOKENS


def expected_end(group: Sequence[Load]) -> int:
    """-> the context a session with the looks GROUP is expected to end with."""
    return EXAM_START_TOKENS + sum(load.tokens for load in group)


def _next(group: list[Load], left: list[Load], budget: int) -> Load | None:
    """-> the look of LEFT that joins GROUP: the one that shares the most files with it among those that fit BUDGET, the first of equals; None when none
    fits."""
    files = frozenset[str]().union(*(load.files for load in group))
    fitting = [load for load in left if expected_end([*group, load]) <= budget]
    return max(fitting, key=lambda load: len(files & load.files), default=None)


def groups(loads: Sequence[Load], budget: int = EXAM_BUDGET_TOKENS) -> list[list[Load]]:
    """-> the sessions for LOADS, each of at least one look. What an earlier session did not reach comes first, then the deep entries: the end of a long
    session gets the least care. A look that EXAM_ALONE_AFTER sessions did not reach is alone."""
    left = sorted(loads, key=lambda load: (-load.misses, not load.deep))  # so a look that has to be alone opens its group and joins none
    found = []
    while left:
        group = [left.pop(0)]
        while group[0].misses < EXAM_ALONE_AFTER and (load := _next(group, left, budget)):
            group.append(load)
            left.remove(load)
        found.append(group)
    return found
