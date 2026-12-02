"""Cite check at plan time: every `path:line` cite in a task Goal, Done or Pattern line must point at a real line, and a symbol named before the cite must sit near it.

Pure: the worktree files are read by path; no git call happens here."""

import os
import re

from .configuration import (
    CITE_DEF_RE,
    CITE_RE,
    CITE_SKIP_DIRS,
    CITE_SYMBOL_BEFORE_RE,
    CITE_URL_RE,
    CITE_WINDOW_LINES,
    CITE_WORD_RE,
)


def cites(text) -> list[tuple[str, int | None, int | None, str]]:
    """-> [(path, line, end line or None, text before the cite)] for each `path:line` or `path:start-end` in one line of text; URLs are not cites."""
    text = CITE_URL_RE.sub(" ", text)
    return [(m[1], int(m[2]), int(m[3]) if m[3] else None, text[: m.start()]) for m in CITE_RE.finditer(text)]


def _first_line(lines, sym):
    """-> the 1-based line of the first definition of sym, else of its first occurrence; None when sym is not in lines."""
    pats = [re.compile(CITE_DEF_RE.format(sym=re.escape(sym))), re.compile(CITE_WORD_RE.format(sym=re.escape(sym)))]
    for pat in pats:
        for i, line in enumerate(lines, 1):
            if pat.search(line):
                return i
    return None


def _inside(worktree, path):
    """-> the real path of path under worktree, or None when it leaves the worktree (a cite may use `..`)."""
    root = os.path.realpath(worktree)
    full = os.path.realpath(os.path.join(root, path))
    return full if os.path.commonpath([root, full]) == root else None


def _bare_hits(worktree, path):
    """-> every worktree-relative file named path (outside CITE_SKIP_DIRS) when path has no directory; [] when it has one."""
    if os.sep in path or "/" in path:
        return []
    found = []
    for root, dirs, files in os.walk(worktree):
        dirs[:] = [d for d in dirs if d not in CITE_SKIP_DIRS]
        if path in files:
            found.append(os.path.relpath(os.path.join(root, path), worktree))
    return found


def _resolve_bare(worktree, path):
    """-> the worktree-relative path of the one file named path when path has no directory and exactly one such file exists outside CITE_SKIP_DIRS; else path unchanged."""
    if os.sep in path or "/" in path:
        return path
    found = _bare_hits(worktree, path)
    return found[0] if len(found) == 1 else path


def _lines(full):
    """-> the lines of the file at full, None when it is not a file."""
    if not os.path.isfile(full):
        return None
    with open(full, encoding="utf-8", errors="replace") as f:
        return f.read().splitlines()


def _symbol_msg(where, path, lines, line, before):
    """-> the message when a symbol named before the cite is not within CITE_WINDOW_LINES of line in lines; None when it holds or no symbol precedes the cite."""
    sym = CITE_SYMBOL_BEFORE_RE.search(before)
    if not sym:
        return None
    name = sym[1]
    near = lines[max(0, line - 1 - CITE_WINDOW_LINES) : line + CITE_WINDOW_LINES]
    word = re.compile(CITE_WORD_RE.format(sym=re.escape(name)))
    if any(word.search(near_line) for near_line in near):
        return None
    real = _first_line(lines, name)
    if real is None:
        return f"{where}: symbol not found in {path}"
    return f"{where} but {name} is at {real}"


def _cite_msg(worktree, where, path, line, end, before):
    """-> the message for one cite that does not hold, None when it holds: path outside the worktree, missing or ambiguous file, line past the end, or a symbol named before the cite that is not within CITE_WINDOW_LINES of it."""
    full = _inside(worktree, path)
    if full is None:
        return f"{where} but {path} is outside the worktree"
    lines = _lines(full)
    if lines is None:
        resolved = _resolve_bare(worktree, path)
        full = _inside(worktree, resolved)
        lines = _lines(full) if full else None
    if lines is None:
        hits = _bare_hits(worktree, path)
        if len(hits) > 1:
            return f"{where} but {path} is ambiguous: {', '.join(sorted(hits))}"
        return f"{where} but {path} is missing"
    if (end or line) > len(lines):
        return f"{where} but {path} has {len(lines)} lines"
    return _symbol_msg(where, path, lines, line, before)


def named_msg(worktree, where, path, sym):
    """-> the message when path (a bare name resolved as in _cite_msg) is missing or does not hold the symbol sym anywhere in that file; None when it holds. A cite that names a symbol is checked by the symbol, not by its line."""
    full = _inside(worktree, _resolve_bare(worktree, path))
    lines = _lines(full) if full else None
    if lines is None:
        return f"{where} but {path} is missing"
    if _first_line(lines, sym) is None:
        return f"{where} but {sym} is not in {path}"
    return None
