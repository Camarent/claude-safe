"""Done and Test targets that must exist when the task runs (`done-missing:` error), and DB tests whose task has no DB env field (`db-env:` warning)."""

import os
import re

from .configuration import DB_ENV_FIELD, DB_ENV_WARN_PREFIX, DB_TEST_RE, DONE_MISSING_PREFIX, DONE_PATH_EXTS
from .plan_files import paths_in, task_paths
from .plan_rules_gates import transitive_deps
from .task_text import field
from .util import read_text

TOKEN_RE = re.compile(r"[\w.\-/]+")  # a word of a Done or Test line; a path when _is_path accepts it
DB_TEST = re.compile(DB_TEST_RE, re.IGNORECASE)


def _is_path(token) -> bool:
    """True when TOKEN is a repo path: a known file extension, and either a `/` in it or a lowercase bare name (`Node.js`, prose like `input/output`, are not paths)."""
    stem, dot, ext = token.rpartition(".")
    if not dot or ext not in DONE_PATH_EXTS:
        return False
    return "/" in token or stem == stem.lower()


def _raw_field(text, name) -> list[str]:
    """-> the values of every `NAME:` line of TEXT, fenced code blocks included (the read the generated rule always made)."""
    return re.findall(rf"^{re.escape(name)}:[ \t]*(.*?)[ \t]*$", text, re.M)


def done_tokens(text, fields, *, include_fences=False) -> list[str]:
    """-> the word tokens (TOKEN_RE) of the values of the FIELDS (task field names such as `Done`) of TEXT, in file order. Fenced code blocks are skipped unless INCLUDE_FENCES."""
    read = _raw_field if include_fences else field
    return [tok for name in fields for value in read(text, name) for tok in TOKEN_RE.findall(value)]


def _targets(text) -> set[str]:
    """-> the repo-relative paths that the Done and Test fields of TEXT name."""
    out = set()
    for token in done_tokens(text, ("Done", "Test")):
        path = token.removeprefix("./").rstrip(".")
        if _is_path(path):
            out.add(path)
    return out


def _visible_ids(ents, tid) -> set[str]:
    """-> the ids whose Predicted paths TID may name: every task of an earlier wave, and TID's depends (transitively)."""
    me = next((e for e in ents if e["id"] == tid), None)
    if me is None:
        return set()
    earlier = {e["id"] for e in ents if e["wave"] < me["wave"]}
    return earlier | transitive_deps(ents, tid)


def _done_missing(d, tid, repo, ents) -> list[str]:
    """-> [a `done-missing:` error] per Done or Test path of TID that is neither in REPO nor a Predicted path of TID or a visible task."""
    text = read_text(os.path.join(d, tid + ".md"))
    allowed = set(paths_in(text))
    for other in _visible_ids(ents, tid):
        allowed |= set(task_paths(d, other))
    return [
        f"{DONE_MISSING_PREFIX} {tid}: {p} is neither in the repo nor a Predicted path of this task or of an earlier-wave or depends task"
        for p in sorted(_targets(text))
        if p not in allowed and not os.path.exists(os.path.join(repo, p))
    ]


def _db_env(d, tid) -> list[str]:
    """-> [a `db-env:` warning] when TID runs a DB test in its Test field and has no non-empty DB env field."""
    text = read_text(os.path.join(d, tid + ".md"))
    runs_db = any(DB_TEST.search(value) for value in field(text, "Test"))
    if not runs_db or any(field(text, DB_ENV_FIELD)):
        return []
    return [f"{DB_ENV_WARN_PREFIX} {tid}: the Test line runs a DB test with no `{DB_ENV_FIELD}:` line (a dev then misses the DB env)"]


def check(d, tid, repo, ents) -> list[str]:
    """-> the `done-missing:` errors and `db-env:` warnings of task TID. ENTS are read_entries(d); REPO is the project root."""
    return _done_missing(d, tid, repo, ents) + _db_env(d, tid)
