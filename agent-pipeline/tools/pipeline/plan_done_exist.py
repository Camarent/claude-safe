"""Done and Test targets that must exist when the task runs (`done-missing:` error), and DB tests whose task has no DB env field (`db-env:` warning)."""

import fnmatch
import glob
import os
import re

from . import plan_files as pf
from .configuration import DB_ENV_FIELD, DB_ENV_WARN_PREFIX, DB_TEST_RE, DONE_MISSING_PREFIX, DONE_PATH_EXTS
from .plan_files import paths_in, task_paths
from .plan_rules_gates import transitive_deps
from .task_text import field
from .util import read_text

DB_TEST = re.compile(DB_TEST_RE, re.IGNORECASE)
GLOB_TOKEN_RE = re.compile(r"[\w.\-/*]+")  # task_text.TOKEN_RE plus `*`: a glob word is one token
GLOB_STAR = "*"  # a Done or Test word with this character is a glob: it is in the repo when a repo file matches it


def _glob_tokens(text) -> list[str]:
    """-> the words of the Done and Test fields of TEXT, a `*` glob kept inside its word."""
    return [tok for name in ("Done", "Test") for value in field(text, name) for tok in GLOB_TOKEN_RE.findall(value)]


def _is_path(token) -> bool:
    """True when TOKEN is a repo path: a known file extension, and either a `/` in it or a lowercase bare name (`Node.js`, prose like `input/output`, are not paths)."""
    stem, dot, ext = token.rpartition(".")
    if not dot or ext not in DONE_PATH_EXTS:
        return False
    return "/" in token or stem == stem.lower()


def _targets(text) -> set[str]:
    """-> the repo-relative paths that the Done and Test fields of TEXT name (a glob word such as `'*test_x*.py'` is one token)."""
    out = set()
    for token in _glob_tokens(text):
        path = token.removeprefix("./").rstrip(".")
        if _is_path(path):
            out.add(path)
    return out


def _visible_ids(ents, tid) -> set[str]:
    """-> the ids whose Predicted paths TID may name: every task of an earlier depth of the depends graph, and TID's depends (transitively)."""
    depths = pf.depth_of(ents)
    if tid not in depths:
        return set()
    earlier = {x for x in depths if depths[x] < depths[tid]}
    return earlier | transitive_deps(ents, tid)


def names_predicted(name, predicted) -> bool:
    """-> True when NAME (a repo path, a bare file name, or a glob of either) names one of the PREDICTED paths:
    equal to it, a glob matching it, or a bare name matching its last segments."""
    return any(fnmatch.fnmatch(p, name) or fnmatch.fnmatch(p, "*/" + name) for p in predicted)


def _in_repo(repo, path) -> bool:
    """-> True when PATH is a file of REPO; a glob (`*` in it) is in the repo when some file of REPO matches it."""
    if GLOB_STAR not in path:
        return os.path.exists(os.path.join(repo, path))
    pattern = os.path.join(glob.escape(repo), "**", path)
    return next(glob.iglob(pattern, recursive=True), None) is not None


def _done_missing(d, tid, repo, ents) -> list[str]:
    """-> [a `done-missing:` error] per Done or Test path of TID that is neither in REPO nor named by a Predicted path of TID or a visible task."""
    text = read_text(os.path.join(d, tid + ".md"))
    predicted = list(paths_in(text))
    for other in _visible_ids(ents, tid):
        predicted += task_paths(d, other)
    return [
        f"{DONE_MISSING_PREFIX} {tid}: {p} is neither in the repo nor a Predicted path of this task or of an earlier-wave or depends task"
        for p in sorted(_targets(text))
        if not names_predicted(p, predicted) and not _in_repo(repo, p)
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
