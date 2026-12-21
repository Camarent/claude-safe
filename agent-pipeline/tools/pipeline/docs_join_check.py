"""Joined-line check on the diff of markdown files (pure, no git call; the caller passes the diff text).

A rewrap that joins two lines shows as a hunk where two adjacent removed lines A and B are
replaced by one added line equal to A+B (or A + one space + B). Such a join can drop the line
break the author meant to keep, so the brief names it for the reviewer to check.
"""

from .configuration import (
    JOIN_DIFF_HEADER,
    JOIN_DIFF_MAX_CHARS,
    JOIN_HUNK_HEADER,
    JOIN_MARKDOWN_SUFFIX,
    JOIN_NEW_FILE_HEADER,
    JOIN_NOTE_TEMPLATE,
)
from .worktrees import job_diff


def _block_joins(path: str, removed: list[str], added: list[str]) -> list[tuple[str, str]]:
    """Added lines of one removed-then-added block that join two adjacent removed lines. A blank removed line is no join partner: a deleted blank line plus a re-added line is not a join."""
    if not (path.endswith(JOIN_MARKDOWN_SUFFIX) and removed and added):
        return []
    pairs = [(removed[i], removed[i + 1]) for i in range(len(removed) - 1) if removed[i].strip() and removed[i + 1].strip()]
    return [(path, text) for text in added if any(text in (a + b, a + " " + b) for a, b in pairs)]


def joined_lines(diff_text: str | None) -> list[tuple[str, str]]:
    """(file, joined text) for each added markdown line that joins two adjacent removed lines of its hunk. Empty for an empty or unparsed diff."""
    out: list[tuple[str, str]] = []
    path = ""
    in_hunk = False
    removed: list[str] = []
    added: list[str] = []

    def flush() -> None:
        out.extend(_block_joins(path, removed, added))
        removed.clear()
        added.clear()

    for line in (diff_text or "").splitlines():
        if line.startswith(JOIN_DIFF_HEADER):
            flush()
            in_hunk, path = False, ""
        elif line.startswith(JOIN_HUNK_HEADER):
            flush()
            in_hunk = True
        elif not in_hunk:
            if line.startswith(JOIN_NEW_FILE_HEADER):
                path = line[len(JOIN_NEW_FILE_HEADER) :]
        elif line.startswith("-"):
            if added:
                flush()
            removed.append(line[1:])
        elif line.startswith("+"):
            added.append(line[1:])
        else:
            flush()
    flush()
    return out


def join_notes(diff_text: str | None) -> list[str]:
    """One line per joined markdown line, for the task gate output the reviewer reads. Empty when the diff joins no line."""
    return [JOIN_NOTE_TEMPLATE.format(path=path, text=text) for path, text in joined_lines(diff_text)]


def task_join_notes(a, task_id: str) -> list[str]:
    """join_notes of the task's job diff read up to JOIN_DIFF_MAX_CHARS, past the reviewer's cut: a join late in a long diff is still named."""
    return join_notes(job_diff(a, task_id, JOIN_DIFF_MAX_CHARS))
