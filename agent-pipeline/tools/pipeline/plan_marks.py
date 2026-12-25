"""The `(rows)`/`(mass)` mark of a `Predicted paths:` item: split it off, write it back, dedup marked items."""

import re

ANNOT_RE = re.compile(r"\s*\((rows|mass)\)\s*$", re.I)  # `path (rows)` = some rows only, `path (mass)` = most or all of a line-based file


def split_mark(item) -> tuple[str, str]:
    """One path item `path (rows)` or `path (mass)` -> (path, mode); mode "" when the item has no mark."""
    am = ANNOT_RE.search(item)
    return ANNOT_RE.sub("", item).strip("` "), (am[1].lower() if am else "")


def mark_item(path, mode) -> str:
    """(path, mode) -> the path item as it is written in a task file: `path (rows)`, or the bare path when MODE is ""."""
    return f"{path} ({mode})" if mode else path


def dedup_marked(items) -> list[str]:
    """The path items ITEMS (each maybe marked) once per mark-free path, in first-seen order; a marked copy wins over an unmarked one."""
    out: dict[str, str] = {}
    for item in items:
        path, mode = split_mark(item)
        if path and (path not in out or (mode and not split_mark(out[path])[1])):
            out[path] = mark_item(path, mode)
    return list(out.values())
