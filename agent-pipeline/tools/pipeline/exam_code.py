"""The changed functions of a file in full, and the places that call them, from `lp nav`. Any language with an outline works; a file without one gives
None, and its reader takes the diff with more context instead (wide_diff)."""

import os
import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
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
    EXAM_FUNCTION_WINDOW,
    EXAM_SHARED_LINE_MIN,
    EXAM_WIDE_CONTEXT,
)
from .util import read_text

Ask = Callable[..., str]  # (repo, "nav", command, ...) -> the lines of `lp`, "" when it has no answer
_HUNK_RE = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True, slots=True)
class Function:
    """A changed function: PLACE is `file:first-last`, TEXT its lines as the branch has them ("" when the entry's own hunks hold all of them), CALLERS the
    excerpts, ALSO the tasks of other entries that changed it too."""

    name: str
    place: str
    text: str
    callers: str
    also: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Span:
    """The commits of the stage in one repo: the folder of its checkout, the base and the branch."""

    root: str
    base: str
    head: str

    def diff(self, path: str, context: int) -> str:
        """-> the diff of file PATH over the stage with CONTEXT lines around each hunk; "" when git gives none."""
        return gitx.try_text(self.root, "diff", "--no-color", f"-U{context}", f"{self.base}...{self.head}", "--", f":(literal){path}")


@dataclass(frozen=True, slots=True)
class Until:
    """ASK, which answers nothing once the moment DEADLINE of CLOCK has passed."""

    deadline: float
    ask: Ask = lp
    clock: Callable[[], float] = time.monotonic

    def __call__(self, *args: str) -> str:
        return "" if self.over() else self.ask(*args)

    def over(self) -> bool:
        """-> True once it answers nothing: an empty answer then says nothing about the file."""
        return self.clock() >= self.deadline


def _telling(line: str) -> bool:
    """-> True when the changed LINE can say which task it comes from."""
    return sum(map(str.isalnum, line)) >= EXAM_SHARED_LINE_MIN


def _stage_hunks(diff: str) -> list[tuple[range, set[str]]]:
    """-> (the lines of the new file at which it stands, the texts it adds or removes) of each hunk of DIFF, made without context."""
    found = []
    for part in re.split(r"(?m)^(?=@@ )", diff)[1:]:
        if place := _HUNK_RE.match(part):
            first, count = int(place[1]), int(place[2] if place[2] is not None else 1)
            found.append((range(first, first + max(count, 1)), {line[1:].strip() for line in part.splitlines()[1:]}))  # one that only removes: the line before
    return found


def _anchor(hunk: str, lines: list[str]) -> set[int]:
    """-> the line of the file LINES next to the change of HUNK, by the nearest text around it that the file holds once; empty when it holds none."""
    head, *body = hunk.splitlines()
    change = next((i for i, line in enumerate(body) if line.startswith(("+", "-"))), len(body))
    before, after = body[:change], [line for line in body[change:] if line.startswith(" ")]
    title = head.split("@@", 2)[-1].strip()  # the line above the hunk that git takes for the head of the function, cut at 80 characters
    around = [*((line[1:].strip(), True) for line in reversed(before)), (title, False), *((line[1:].strip(), True) for line in after)]
    for text, whole in around:
        places = [n for n, line in enumerate(lines, 1) if (line.strip() == text if whole else line.strip().startswith(text))] if _telling(text) else []
        if len(places) == 1:
            return set(places)
    return set()


def _places(hunks: Iterable[str], stage: list[tuple[range, set[str]]], lines: list[str], shared: bool) -> set[int]:
    """-> the lines of the file LINES, as the branch has it, where the HUNKS of some tasks stand now. A hunk of the STAGE that shares a line with one of them
    is its place. A later task may have written over all of its lines: then, and always in a file that others changed too (SHARED), the text around
    it says where it was."""
    found: set[int] = set()
    for hunk in hunks:
        told = {text for line in hunk.splitlines()[1:] if line.startswith(("+", "-")) and _telling(text := line[1:].strip())}
        mine = {n for place, texts in stage if texts & told for n in place}
        found |= mine | (_anchor(hunk, lines) if shared or not mine else set())
    return found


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
    """-> the places that use the definition AT (line, its text, name) of file PATH outside its OWN lines, the nearest first: an excerpt per call, a line for
    any other use."""
    line, text, name = at
    found = re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text)
    rows = [(place, row) for row in ask(root, "nav", "refs", path, f"{line}:{found.start() + 1 if found else 1}").splitlines() if (place := _row_place(row))]
    outside = [(place, row) for place, row in rows if not (place[0] == path and place[1] in own)]
    used = [(place, row) for place, row in outside if not is_test(place[0])]
    # stable: the calls first, then imports and the like; among them the same file, then the same folder
    used.sort(key=lambda hit: (f"{name}(" not in hit[1], hit[0][0] != path, os.path.dirname(hit[0][0]) != os.path.dirname(path)))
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


def _windows(lines: list[str], first: int, last: int, focus: set[int]) -> str:
    """-> the lines FIRST to LAST of LINES: all of them, or for a long function its head and the lines around those of FOCUS."""
    if last - first < EXAM_FUNCTION_MAX_LINES:
        return "\n".join(lines[first - 1 : last])
    near = {m for n in {first, *(focus & set(range(first, last + 1)))} for m in range(n - EXAM_FUNCTION_WINDOW, n + EXAM_FUNCTION_WINDOW + 1)}
    out, skipped = [], 0
    for n in range(first, last + 1):
        if n in near:
            out += [f"[... {skipped} lines]"] * bool(skipped) + [lines[n - 1]]
            skipped = 0
        else:
            skipped += 1
    return "\n".join(out + [f"[... {skipped} lines]"] * bool(skipped))


def _focus(mine: set[int], hunks: Sequence[str], lines: list[str]) -> set[int]:
    """-> those of the lines MINE of the file LINES that the HUNKS of an entry wrote; all of MINE when none of them is there any more. A hunk of the stage may
    be a whole new function of which the entry changed one line: that line is what a window is about."""
    added = _added(hunks)
    return {n for n in mine if n <= len(lines) and _telling(lines[n - 1]) and lines[n - 1].strip() in added} or mine


def _added(hunks: Sequence[str]) -> set[str]:
    return {line[1:].strip() for hunk in hunks for line in hunk.splitlines() if line.startswith("+")}


def _all_in(texts: set[str], lines: Sequence[str]) -> bool:
    """-> True when each of LINES that holds text is one of TEXTS."""
    return all(line.strip() in texts for line in lines if line.strip())


def functions(span: Span, path: str, hunks: Sequence[str], others: Mapping[str, Sequence[str]], ask: Ask) -> list[Function] | None:
    """-> the functions of file PATH that the HUNKS of an entry's tasks touch, with the text the branch has now, whoever wrote it last; None when `lp` has no
    outline of the file. OTHERS: {task of another entry: its hunks in the file}, so that a function says who else changed it."""
    lines = read_text(os.path.join(span.root, path)).splitlines()
    starts = _starts(span.root, path, len(lines), ask)
    if not starts:
        return None
    stage = _stage_hunks(span.diff(path, 0))
    mine = _places(hunks, stage, lines, bool(others))
    theirs = {ref: _places(more, stage, lines, True) for ref, more in others.items()}
    added, focus = _added(hunks), _focus(mine, hunks, lines)
    found = []
    for (first, name), after in zip(starts, [*(ln for ln, _ in starts[1:]), len(lines) + 1], strict=True):
        own = range(first, after)
        if mine.isdisjoint(own):
            continue
        last = _extent(lines, first, after)
        also = tuple(ref for ref, places in theirs.items() if not places.isdisjoint(own))
        shown = not also and _all_in(added, lines[first - 1 : last])  # the entry's own hunks hold all of it
        text = "" if shown else _windows(lines, leading_comment_start(lines, first), last, focus & set(own) or mine)
        plain = code_name(name) or name
        found.append(Function(plain, f"{path}:{first}-{last}", text, _callers(span.root, path, (first, lines[first - 1], plain), own, ask), also))
    return found


def wide_diff(span: Span, path: str) -> str:
    """-> the diff of file PATH over the stage with EXAM_WIDE_CONTEXT lines around each hunk."""
    return span.diff(path, EXAM_WIDE_CONTEXT)
