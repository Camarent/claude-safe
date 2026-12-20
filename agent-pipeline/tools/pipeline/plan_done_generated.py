"""`generated:` warning: a task's Done names a generated file (a generated-list path such as API exports, knip baseline, pinned lists, or a tracked file whose header carries the `generated_marker`) that its Predicted paths lack. The dev never edits such a file by hand, so the Done would be met by a rewrite the dev does not run."""

import fnmatch
import os

from .configuration import GENERATED_LIST_GLOBS, GENERATED_WARN_PREFIX, repo_path
from .generated import generated_among, marker
from .plan_files import paths_in
from .stagedir import workspace_of
from .task_text import done_tokens
from .util import read_text


def _listed(path) -> bool:
    """True when repo-relative PATH matches one of the GENERATED_LIST_GLOBS."""
    return any(fnmatch.fnmatchcase(path, g) for g in GENERATED_LIST_GLOBS)


def check(d, tid) -> list[str]:
    """-> [a `generated:` warning] per generated path that task TID's Done names and its Predicted paths do not list. A generated path is one matching GENERATED_LIST_GLOBS or one whose header matches the project `generated_marker` in the repo of the workspace above D. A Done path that Predicted paths list passes; a Done with no generated path passes."""
    text = read_text(os.path.join(d, tid + ".md"))
    predicted = set(paths_in(text))
    named = sorted({t.strip(".") for t in done_tokens(text, ("Done",), include_fences=True) if "/" in t or "." in t})
    ws = workspace_of(d)
    headed = set(generated_among(repo_path(ws), named, marker(ws)))
    return [
        f"{GENERATED_WARN_PREFIX} {tid}: Done names generated path {p}: a gate or generator rewrites it, so list it under Predicted paths"
        for p in named
        if (_listed(p) or p in headed) and p not in predicted
    ]
