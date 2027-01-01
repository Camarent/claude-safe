"""The changed functions of a file in full, and the places that call them, from `lp nav`. Any language with an outline works; a file without one gives
None, and its reader takes the diff with more context instead (wide_diff)."""

import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from codenames import code_name, hit_file
from search.chunks import leading_comment_start
from search.leadparts import definitions, is_test
from search.lpcall import lp

from . import gitx
from .configuration.exam_batches import (
    EXAM_CALLER_CONTEXT,
    EXAM_CALLERS_MAX,
    EXAM_FUNCTION_MAX_LINES,
    EXAM_SHARED_LINE_MIN,
    EXAM_WIDE_CONTEXT,
)
from .util import read_text

Ask = Callable[..., str]  # (repo, "nav", command, ...) -> the lines of `lp`, "" when it has no answer
_HUNK_RE = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True, slots=True)
class Function:
    """A changed function: PLACE is `file:first-last`, TEXT its lines ("" when the diff holds all of them or they are too many), CALLERS the excerpts."""

    name: str
    place: str
    text: str
    callers: str


@dataclass(frozen=True, slots=True)
class Span:
    """The commits of the stage in one repo: the folder of its checkout, the base and the branch."""

    root: str
    base: str
    head: str

    def diff(self, path: str, context: int) -> str:
        """-> the diff of file PATH over the stage with CONTEXT lines around each hunk; "" when git gives none."""
        return gitx.try_text(self.root, "diff", "--no-color", f"-U{context}", f"{self.base}...{self.head}", "--", f":(literal){path}")


def until(deadline: float, ask: Ask = lp, clock: Callable[[], float] = time.monotonic) -> Ask:
    """-> ASK that answers nothing once the moment DEADLINE of CLOCK has passed."""
    return lambda *args: ask(*args) if clock() < deadline else ""


def _telling(line: str) -> bool:
    """-> True when the changed LINE can say which task it comes from."""
    return sum(map(str.isalnum, line)) >= EXAM_SHARED_LINE_MIN


def _own_lines(diff: str, changed: set[str]) -> tuple[set[int], set[int]]:
    """-> (the lines of the new file at which a hunk of DIFF, made without context, stands that shares a line with CHANGED, all lines DIFF added)."""
    mine: set[int] = set()
    added: set[int] = set()
    for part in re.split(r"(?m)^(?=@@ )", diff)[1:]:
        found = _HUNK_RE.match(part)
        if not found:
            continue
        first, count = int(found[1]), int(found[2] if found[2] is not None else 1)
        lines = set(range(first, first + max(count, 1)))  # a hunk that only removes stands at the line before it
        added |= lines if count else set()
        if any(line[1:].strip() in changed for line in part.splitlines()[1:]):
            mine |= lines
    return mine, added


def _row_place(row: str) -> tuple[str, int] | None:
    """-> (file, line) of a hit ROW of `lp nav refs`; None for a note."""
    path = hit_file(row)
    if row.startswith("#") or not path:
        return None
    line = row.split(None, 1)[0][len(path) + 1 :].split(":")[0]
    return (path, int(line)) if line.isdigit() else None


def _excerpt(root: str, path: str, line: int) -> str:
    lines = read_text(os.path.join(root, path)).splitlines()
    first = max(1, line - EXAM_CALLER_CONTEXT)
    return f"{path}:{line}\n" + "\n".join(lines[first - 1 : line + EXAM_CALLER_CONTEXT])


def _callers(root: str, path: str, at: tuple[int, str, str], own: range, ask: Ask) -> str:
    """-> the places that use the definition AT (line, its text, name) of file PATH outside its OWN lines: an excerpt per call, a line for any other use."""
    line, text, name = at
    found = re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text)
    rows = [(place, row) for row in ask(root, "nav", "refs", path, f"{line}:{found.start() + 1 if found else 1}").splitlines() if (place := _row_place(row))]
    outside = [(place, row) for place, row in rows if not (place[0] == path and place[1] in own)]
    used = [(place, row) for place, row in outside if not is_test(place[0])]
    used.sort(key=lambda hit: f"{name}(" not in hit[1])  # stable: the calls first, then imports and the like
    shown = [_excerpt(root, *place) if f"{name}(" in row else row for place, row in used[:EXAM_CALLERS_MAX]]
    if len(used) > EXAM_CALLERS_MAX:
        shown.append(f"and {len(used) - EXAM_CALLERS_MAX} more: `lp nav refs {path} {line}`")
    if tests := len(outside) - len(used):
        shown.append(f"{tests} use(s) in tests")
    return "\n".join(shown)


def _starts(root: str, path: str, count: int, ask: Ask) -> list[tuple[int, str]]:
    """-> (line, name) of each definition `lp` lists for file PATH of COUNT lines, in order."""
    return sorted((ln, name) for ln, name in definitions(ask(root, "nav", "outline", path).splitlines()) if ln <= count)


def _extent(lines: list[str], first: int, after: int) -> int:
    """-> the last line with text of the definition that starts at line FIRST, before line AFTER."""
    return max(ln for ln in range(first, after) if ln == first or lines[ln - 1].strip())


def functions(span: Span, path: str, changed: set[str], ask: Ask) -> list[Function] | None:
    """-> the functions of file PATH that the lines CHANGED (without sign) of an entry's tasks touch, as the branch has them; None when `lp` has no
    outline of the file."""
    lines = read_text(os.path.join(span.root, path)).splitlines()
    starts = _starts(span.root, path, len(lines), ask)
    if not starts:
        return None
    mine, added = _own_lines(span.diff(path, 0), {text for line in changed if _telling(text := line.strip())})
    found = []
    for (first, name), after in zip(starts, [*(ln for ln, _ in starts[1:]), len(lines) + 1], strict=True):
        own = range(first, after)
        if mine.isdisjoint(own):
            continue
        last = _extent(lines, first, after)
        whole = all(ln in added or not lines[ln - 1].strip() for ln in range(first, last + 1))
        long = last - first >= EXAM_FUNCTION_MAX_LINES
        text = "" if whole or long else "\n".join(lines[leading_comment_start(lines, first) - 1 : last])
        callers = _callers(span.root, path, (first, lines[first - 1], code_name(name) or name), own, ask)
        found.append(Function(name, f"{path}:{first}-{last}", text, callers))
    return found


def wide_diff(span: Span, path: str) -> str:
    """-> the diff of file PATH over the stage with EXAM_WIDE_CONTEXT lines around each hunk."""
    return span.diff(path, EXAM_WIDE_CONTEXT)
