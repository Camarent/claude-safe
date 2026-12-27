"""plan.py check, per-task part: a task that deletes or renames a module must list each docs file that still links that module in its Predicted paths. check_doc_links returns one `docs-link:` error per (doc, module) pair; the mount task re-exports it."""

import os
import re

from . import task_text
from .configuration import project
from .plan_files import PATH_FILE, paths_in
from .util import read_text

REMOVE_RE = re.compile(r"\b(?:delete|deletes|deleted|remove|removes|removed|rename|renames|renamed)\b", re.IGNORECASE)
RENAME_RE = re.compile(r"\b(?:rename|renames|renamed)\b", re.IGNORECASE)
CLAUSE_SPLIT_RE = re.compile(r"[,;]|\band\b", re.IGNORECASE)


def removed_paths(text) -> set[str]:
    """Paths a Goal:/Done: clause removes: the deleted or removed path, and for a rename only the path before ` to ` (the new name stays)."""
    names: set[str] = set()
    for _, value in task_text.lines(text, "Goal", "Done"):
        for clause in CLAUSE_SPLIT_RE.split(value):
            if not REMOVE_RE.search(clause):
                continue
            part = re.split(r"\bto\b", clause, maxsplit=1, flags=re.IGNORECASE)[0] if RENAME_RE.search(clause) else clause
            names.update(m.group(0) for m in re.finditer(PATH_FILE, part))
    return names


def _docs(repo) -> list[str]:
    """Repo-relative paths of each markdown file under the project's docs_dir, [] when none is set or it is absent."""
    docs_dir = str(project(repo).get("docs_dir") or "")
    root = os.path.join(repo, docs_dir)
    if not docs_dir or not os.path.isdir(root):
        return []
    found: list[str] = []
    for dirpath, _, files in os.walk(root):
        found.extend(os.path.relpath(os.path.join(dirpath, f), repo) for f in files if f.endswith(".md"))
    return sorted(found)


def links(path, doc_text) -> bool:
    """True when DOC_TEXT names PATH as a whole path, not as part of a longer one (`PATH.bak` is another file; `PATH.` at a sentence end is the same one)."""
    return re.search(r"(?<![\w/.-])(?:\./)?" + re.escape(path) + r"(?![\w-]|\.\w)", doc_text) is not None


def check_doc_links(d, tid, repo) -> list[str]:
    """`docs-link:` errors: a docs file links a module this task deletes or renames, and the task does not list that doc in Predicted paths."""
    text = read_text(os.path.join(d, tid + ".md"))
    removed = removed_paths(text)
    if not removed:
        return []
    predicted = set(paths_in(text))
    probs: list[str] = []
    for doc in _docs(repo):
        if doc in predicted:
            continue
        doc_text = read_text(os.path.join(repo, doc))
        probs.extend(
            f"docs-link: {tid}: {doc} links {path}, which this task deletes or renames; list {doc} in Predicted paths"
            for path in sorted(removed)
            if links(path, doc_text)
        )
    return probs
