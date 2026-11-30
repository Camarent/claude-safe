"""Job-time doc cite check: at the end of a task, the docs the job diff changes are read whole and their cites checked; an unchanged doc is checked only for the cites that name a path the diff changes.

Pure: the diff text, the worktree and the project settings come in as arguments. The changed paths come from docs_impact (the diff headers); the cites are checked by cite_check, the same test the whole-docs check (steps_finaltest.doc_cites) uses."""

import os

from . import cite_check, docs_impact, generated
from .configuration import DOC_CITES_JOB_DEFAULT, DOC_CITES_JOB_KEY, GENERATED_MARKER_KEY, GENERATED_MARKER_RE, docs_dir_of


def _names_changed(text, changed) -> bool:
    """-> True when the doc line text holds a cite of a changed path."""
    return any(c[0] in changed for c in cite_check.cites(text))


def check(worktree, diff_text, cfg) -> list[str]:
    """-> [message] for each cite that does not hold in the docs under cfg's docs folder the job checks: every line of a doc the diff changes, and the lines of the other docs that cite a changed path. Generated docs are skipped; no docs folder -> []."""
    docs = docs_dir_of(cfg)
    if not docs:
        return []
    changed = docs_impact.changed_paths(diff_text)[0]
    rx = str(cfg.get(GENERATED_MARKER_KEY) or GENERATED_MARKER_RE)
    rows: list[tuple[str, int, str]] = []
    for doc in docs_impact.doc_files(worktree, docs):
        full = os.path.join(worktree, doc)
        if not os.path.isfile(full) or generated.is_generated(full, rx):
            continue
        with open(full, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        rows.extend((doc, ln, text) for ln, text in enumerate(lines, 1) if doc in changed or _names_changed(text, changed))
    return cite_check.check(worktree, rows, "")


def findings(worktree, diff_text, cfg) -> str:
    """-> the FAIL note naming each cite of the checked docs that does not hold, else "". Off when the `doc_cites_job` key of pipeline.json is false; no job diff (None or empty) -> ""."""
    if not cfg.get(DOC_CITES_JOB_KEY, DOC_CITES_JOB_DEFAULT) or not diff_text:
        return ""
    msgs = check(worktree, diff_text, cfg)
    if not msgs:
        return ""
    return "\n".join(["FAIL doc cite check: a doc the job changes, or that cites a file the job changes, has a cite that does not hold:", *msgs])
