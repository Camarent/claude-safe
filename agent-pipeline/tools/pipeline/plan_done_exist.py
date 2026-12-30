"""Done and Test targets that must exist when the task runs (`done-missing:` error), quoted texts a Done line changes or keeps
that no listed file holds (`done-symbol:` warning), and DB tests whose task has no DB env field (`db-env:` warning)."""

import fnmatch
import glob
import os
import re

from . import plan_files as pf
from .configuration import DB_ENV_FIELD, DB_ENV_WARN_PREFIX, DB_TEST_RE, DONE_MISSING_PREFIX, DONE_PATH_EXTS, DONE_SYMBOL_PREFIX
from .plan_files import paths_in, task_paths
from .plan_rules_gates import transitive_deps
from .task_text import done_block, field
from .util import read_text

DB_TEST = re.compile(DB_TEST_RE, re.IGNORECASE)
GLOB_TOKEN_RE = re.compile(r"[\w.\-/*]+")  # task_text.TOKEN_RE plus `*`: a glob word is one token
QUOTED = r"(?:`([^`\n]{3,80})`|\"([^\"\n]{3,80})\")"  # a symbol or help text as a Done line quotes it
# a quoted text that must exist before the task: the object of a removal or rename, or the subject of a line that says it stays or goes
OLD_TEXT_RES = (
    re.compile(r"\b(?:remov(?:e|es|ed)|drop(?:s|ped)?|delet(?:e|es|ed)|renam(?:e|es|ed)|replac(?:e|es|ed)) (?:\w+ ){0,2}" + QUOTED, re.IGNORECASE),
    re.compile(QUOTED + r" (?:stays?|(?:is|are) (?:kept|removed|gone|renamed|unchanged|no longer))\b", re.IGNORECASE),
)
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


def _held_texts(repo, predicted) -> list[str] | None:
    """-> the text of each PREDICTED file that REPO holds; None when an entry is a folder or a glob (the task lists no single files)."""
    paths = [os.path.join(repo, p) for p in predicted]
    if any(GLOB_STAR in p or os.path.isdir(p) for p in paths):
        return None
    return [read_text(p) for p in paths if os.path.isfile(p)]


def _done_symbols(d, tid, repo, ents) -> list[str]:
    """-> [a `done-symbol:` warning] per quoted text that the Done lines of TID remove, rename or keep and that no file of its Predicted paths holds.
    Silent when no such file exists yet, and for a text a task it depends on names (that task may make it)."""
    text = read_text(os.path.join(d, tid + ".md"))
    held = _held_texts(repo, paths_in(text))
    if not held:
        return []
    before = "\n".join(read_text(os.path.join(d, dep + ".md")) for dep in transitive_deps(ents, tid))
    quoted = {q for pattern in OLD_TEXT_RES for m in pattern.finditer("\n".join(done_block(text))) for q in m.groups() if q}
    return [
        f"{DONE_SYMBOL_PREFIX} {tid}: Done changes or keeps `{q}`, which no file of Predicted paths holds: name the file that has it, or correct the text"
        for q in sorted(quoted)
        if (name := q.split("(")[0].strip() or q) not in before and not any(name in t for t in held)
    ]


def _db_env(d, tid) -> list[str]:
    """-> [a `db-env:` warning] when TID runs a DB test in its Test field and has no non-empty DB env field."""
    text = read_text(os.path.join(d, tid + ".md"))
    runs_db = any(DB_TEST.search(value) for value in field(text, "Test"))
    if not runs_db or any(field(text, DB_ENV_FIELD)):
        return []
    return [f"{DB_ENV_WARN_PREFIX} {tid}: the Test line runs a DB test with no `{DB_ENV_FIELD}:` line (a dev then misses the DB env)"]


def check(d, tid, repo, ents) -> list[str]:
    """-> the `done-missing:` errors and the `done-symbol:` and `db-env:` warnings of task TID. ENTS are read_entries(d); REPO is the project root."""
    return _done_missing(d, tid, repo, ents) + _done_symbols(d, tid, repo, ents) + _db_env(d, tid)
