"""Scope boundary advisory of the plan check: a code task that names a nearby shared module as its Pattern, outside its Predicted paths, with no boundary wording."""

import os
import re

from .configuration import (
    SCOPE_BOUNDARY_RE,
    SCOPE_NON_CODE_EXTS,
    SCOPE_PATTERN_RE,
    SCOPE_TEST_RE,
    SCOPE_WARN_PREFIX,
)
from .plan_files import paths_in, task_type
from .plan_rules_gates import _covers, _is_docs_path
from .util import read_text


def check_scope_boundary(d, tid, repo) -> list[str]:
    """`scope-boundary:` warning (never fails a check): the task is `Type: code`, its Pattern file exists in REPO as a code file (not a test, not a document) and no Predicted path covers it, and the task text has no boundary wording (a `Scope:` line or `do not touch`). The message gives the `Scope: X only, do not touch Y` line to add. "" REPO = no check."""
    if not repo:
        return []
    text = read_text(os.path.join(d, tid + ".md"))
    m = re.search(SCOPE_PATTERN_RE, text)
    if task_type(text) != "code" or not m:
        return []
    shared = m[1]
    if (
        not os.path.isfile(os.path.join(repo, shared))
        or re.search(SCOPE_TEST_RE, shared)
        or _is_docs_path(shared)
        or shared.lower().endswith(SCOPE_NON_CODE_EXTS)
    ):
        return []
    predicted = paths_in(text)
    if any(_covers(p, shared) for p in predicted) or re.search(SCOPE_BOUNDARY_RE, text):
        return []
    return [
        f"{SCOPE_WARN_PREFIX} {tid}: Pattern names {shared}, a code file outside Predicted paths with no boundary wording: add the line `Scope: {', '.join(predicted) or '<your files>'} only, do not touch {shared}`"
    ]
