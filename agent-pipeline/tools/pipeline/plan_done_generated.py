"""`generated:` warning: a task's Done names a generated-list path (API exports, knip baseline, pinned lists) that its Predicted paths lack. The dev never edits such a file by hand, so the Done would be met by a gate rewrite the dev does not run."""

import fnmatch
import os
import re

from .configuration import GENERATED_LIST_GLOBS, GENERATED_WARN_PREFIX
from .plan_files import paths_in
from .util import read_text

DONE_RE = re.compile(r"(?m)^Done:[ \t]*(.*)$")  # the Done field line of a task file
TOKEN_RE = re.compile(r"[\w.\-/]+")  # a word of a Done line; a path when it has a `/` or a `.`


def _listed(path) -> bool:
    """True when repo-relative PATH matches one of the GENERATED_LIST_GLOBS."""
    return any(fnmatch.fnmatchcase(path, g) for g in GENERATED_LIST_GLOBS)


def check(d, tid) -> list[str]:
    """-> [a `generated:` warning] per generated-list path that task TID's Done names and its Predicted paths do not list. A Done path that Predicted paths list passes; a Done with no generated-list path passes."""
    text = read_text(os.path.join(d, tid + ".md"))
    predicted = set(paths_in(text))
    named = {t.strip(".") for m in DONE_RE.finditer(text) for t in TOKEN_RE.findall(m[1]) if "/" in t or "." in t}
    return [
        f"{GENERATED_WARN_PREFIX} {tid}: Done names generated-list path {p}: a gate rewrites it, so list it under Predicted paths"
        for p in sorted(named)
        if _listed(p) and p not in predicted
    ]
