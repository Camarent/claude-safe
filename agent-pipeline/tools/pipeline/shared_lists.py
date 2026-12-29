"""Shared list files (SHARED_LIST_DIRS): tasks only delete their own lines from them, so they order nothing unless a task rewrites them, and a
conflict that only involves them resolves by script: two tasks deleting adjacent lines clash in git, yet the answer is mechanical. Used by every
squash merge, merge, rebase and cherry-pick the pipeline runs. Never `merge=union`: it brings deleted lines back."""

import os
import re
from collections import Counter

from . import gitx
from .baseline_diff import COMMENT, SEP
from .configuration import SHARED_LIST_DIRS, SHARED_LIST_REWRITE_NEGATION_RE, SHARED_LIST_REWRITE_RE
from .util import write_text

BASE, OURS, THEIRS = 1, 2, 3  # the index stages of an unmerged entry


def is_shared_list(path) -> bool:
    """True for a shared list file or folder (SHARED_LIST_DIRS)."""
    return any(folder in path.rstrip("/").split("/") for folder in SHARED_LIST_DIRS)


def rewrites_shared_lists(text) -> bool:
    """True when a clause of the task TEXT runs a rewrite of the shared lists (SHARED_LIST_REWRITE_RE) and does not forbid it."""
    return any(re.search(SHARED_LIST_REWRITE_RE, clause) and not re.search(SHARED_LIST_REWRITE_NEGATION_RE, clause) for clause in re.split(r"\. |;|\n", text))


def ordered_modes(text, modes: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """-> the path MODES of the task file TEXT, its shared lists marked `mass` when the task rewrites them: ordered like any mass edit."""
    if not rewrites_shared_lists(text):
        return modes
    return [(p, "mass" if is_shared_list(p) else m) for p, m in modes]


def _key(line: str) -> str:
    """-> LINE without its trailing count: two lines with one key contradict each other."""
    return line.rpartition(SEP)[0] or line


def _entries(text: str) -> set[str]:
    return {line for line in text.splitlines() if line.strip() and not line.startswith(COMMENT)}


def merged_list(base: str | None, ours: str | None, theirs: str | None) -> str | None:
    """-> the three-way merge of one list file (None = the side has no file): the lines both sides kept plus the lines either side added, so a
    deletion from either side wins; the comment head, then the lines sorted by key. "" = no line is left and a side removed the file: remove it.
    None = both sides changed the count of one key: not mechanical."""
    b, o, t = (_entries(x or "") for x in (base, ours, theirs))
    lines = (b & o & t) | (o - b) | (t - b)
    if any(n > 1 for n in Counter(map(_key, lines)).values()):
        return None
    if not lines and (ours is None or theirs is None):
        return ""
    head = [line for line in (ours if ours is not None else theirs or "").splitlines() if line.startswith(COMMENT)]
    return "".join(f"{line}\n" for line in [*head, *sorted(lines, key=_key)])


def _unmerged(repo) -> dict[str, dict[int, str]]:
    """-> {file: {index stage: blob sha}} of the unmerged entries of REPO."""
    stages: dict[str, dict[int, str]] = {}
    for entry in gitx.out(repo, "ls-files", "-u", "-z").split("\0"):
        if entry:
            meta, name = entry.split("\t", 1)
            blob, stage = meta.split()[1:]
            stages.setdefault(name, {})[int(stage)] = blob
    return stages


def resolve(repo) -> bool:
    """Resolve and stage the conflicts of REPO when every unmerged file is a shared list that merges mechanically. -> True when done; False
    changes nothing (no conflict, or one a merger must read: the caller fails or escalates as before)."""
    stages = _unmerged(repo)
    if not stages or not all(map(is_shared_list, stages)):
        return False
    results = {}
    for name, blobs in stages.items():
        texts = (gitx.run(repo, "cat-file", "blob", blobs[s]).stdout if s in blobs else None for s in (BASE, OURS, THEIRS))
        results[name] = merged_list(*texts)
    if None in results.values():
        return False
    for name, text in results.items():
        if text:
            os.makedirs(os.path.dirname(os.path.join(repo, name)), exist_ok=True)
            write_text(os.path.join(repo, name), text)
            gitx.out(repo, "add", "--", name)
        else:
            gitx.out(repo, "rm", "-q", "-f", "--", name)
    return True
