"""scopeguard: files a job changed outside its task's `Predicted paths:`, found by script.

`unplanned` lists the changed paths outside the predicted ones; a file named in the task text, and the kinds listed in the `scope_allow` setting (a test tied to a predicted file, docs, notes), are no finding. `changed_paths` gives the changed paths of a job for the scope list (scope_list.py). The scope list is the only reader: the reviewer judges the files, a listed file is never a FAIL by itself."""

import os
import re

from . import worktree_base, worktree_marks, worktree_merge
from .configuration import SCOPE_NOTES_DIR, SCOPE_STEM_MIN, SCOPE_TEST_RE, work_branch
from .generated import generated_among


def _stems(predicted):
    stems = (os.path.splitext(os.path.basename(p.rstrip("/")))[0].lower() for p in predicted)
    return [s for s in stems if len(s) >= SCOPE_STEM_MIN]


def _allowed(path, kinds, predicted, docs_dir):
    low = path.lower()
    if "tests" in kinds and re.search(SCOPE_TEST_RE, path) and any(s in low for s in _stems(predicted)):
        return True
    if "docs" in kinds and (path.startswith(docs_dir.rstrip("/") + "/") or low.endswith(".md")):
        return True
    return "notes" in kinds and path.startswith(SCOPE_NOTES_DIR + "/")


def unplanned(changed, predicted, text, kinds, docs_dir, generated=()) -> list[str]:
    """-> the CHANGED paths that are outside PREDICTED, not named in the task TEXT and not of an allowed kind (KINDS, see `scope_allow`). A path in GENERATED (a generated file, see generated.py) is no finding while a predicted source file changed: it is the generator's output."""
    source_changed = any(worktree_merge.predicted_match(p, predicted, "") for p in changed if p not in generated)
    return [
        p
        for p in changed
        if not worktree_merge.predicted_match(p, predicted, "")
        and p not in text
        and not _allowed(p, kinds, predicted, docs_dir)
        and not (p in generated and source_changed)
    ]


def changed_paths(a, task_id, rx=None):
    """-> (workspace-relative paths changed on the job branch (every repo of the job), those of them that are generated files per regex RX), ([], []) when there is no job."""
    d = getattr(a, "dir", ".")
    cfg, branch, parts = worktree_marks.task_parts(d, a.stage, task_id)
    want = work_branch(cfg, a.stage)
    out, gen = [], []
    for rel, r, w in parts:
        names = [n for n in worktree_base.git(w, "diff", "--name-only", f"{worktree_base.base_branch(r, want)}...{branch}", check=False).split("\n") if n]
        out += [os.path.join(rel, n) if rel else n for n in names]
        gen += [os.path.join(rel, n) if rel else n for n in generated_among(w, names, rx)] if rx else []
    return out, gen
