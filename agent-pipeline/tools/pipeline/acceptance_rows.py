"""Row-count MANUAL items: an `eyes:` line that names one repo-relative file and its row count is decided by the script, never by the reviewer."""

import csv
import io
import os
import re

from .configuration import FAIL, PASS, ROW_COUNT_EYES_RE

_SEPARATOR_CELL_RE = re.compile(r":?-+:?")


def _is_separator(ln) -> bool:
    """-> True when LN is a markdown table separator line: `|` cells made of dashes, with or without outer pipes."""
    if "|" not in ln:
        return False
    cells = [c.strip() for c in ln.strip().strip("|").split("|")]
    return all(_SEPARATOR_CELL_RE.fullmatch(c) for c in cells)


def _table_rows(text) -> int:
    """-> data rows of the markdown tables in TEXT: a table is a header line with `|`, then a separator line, then the `|` lines up to the first blank or pipe-less line; the header and separator are not counted."""
    lines = text.splitlines()
    rows, i = 0, 0
    while i < len(lines):
        if i + 1 < len(lines) and "|" in lines[i] and _is_separator(lines[i + 1]):
            j = i + 2
            while j < len(lines) and "|" in lines[j]:
                j += 1
            rows += j - (i + 2)
            i = j
        else:
            i += 1
    return rows


def _data_rows(name, text) -> int | None:
    """-> the data rows of a CSV (header excluded), a JSONL (every non-blank line) or a markdown table file; None for any other file type."""
    suffix = os.path.splitext(name)[1].lower()
    if suffix == ".csv":
        rows = [r for r in csv.reader(io.StringIO(text)) if any(cell.strip() for cell in r)]
        return max(len(rows) - 1, 0)
    if suffix == ".jsonl":
        return sum(1 for ln in text.splitlines() if ln.strip())
    if suffix == ".md":
        return _table_rows(text)
    return None


def _judge(match, worktree) -> tuple[str, str]:
    """-> (verdict, evidence) of one row-count item MATCH against the files of WORKTREE. A path outside WORKTREE is not read."""
    rel = match["path"]
    root = os.path.realpath(worktree)
    target = os.path.realpath(os.path.join(root, rel))
    if os.path.commonpath([root, target]) != root:
        return FAIL, f"`{rel}` leaves the worktree, not read"
    if not os.path.isfile(target):
        return FAIL, f"`{rel}` not found in the stage worktree"
    with open(target, encoding="utf-8", errors="replace") as f:
        try:
            n = _data_rows(rel, f.read())
        except csv.Error as err:
            return FAIL, f"`{rel}` cannot be read as CSV, rows not counted: {err}"
    if n is None:
        return FAIL, f"`{rel}` is not a markdown table, CSV or JSONL file, rows not counted"
    want = int(match["rows"])
    ok = n >= want if match["at_least"] else n == want
    return (PASS if ok else FAIL), f"{n} data rows in `{rel}`"


def count_row_items(texts, worktree) -> dict[int, tuple[str, str]]:
    """-> {index in TEXTS: (verdict, text)} for each `eyes:` text of the row-count form, judged by the script against WORKTREE; text is the item text with the evidence. Other texts are absent and go to the reviewer."""
    decided = {}
    for i, text in enumerate(texts):
        match = ROW_COUNT_EYES_RE.fullmatch(text.strip())
        if match:
            verdict, evidence = _judge(match, worktree)
            decided[i] = (verdict, f"{text} (script: {evidence})")
    return decided
