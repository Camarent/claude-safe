"""Docs beside the audits: whether final-docs may run together with the audits (no file the docs writer edits is read by an auditor)."""

from . import gitx
from .audit_format import audit_base, stage_work_branch
from .configuration import DOCS_WRITES


def docs_overlap(writes, reads) -> bool:
    """True when a path the docs writer edits (a file, or a folder written `dir/`) is among the paths READS that an auditor reads."""
    return any(r == w or (w.endswith("/") and r.startswith(w)) for w in writes for r in reads)


def docs_beside_audits(a, cfg, audit_dir, writes=DOCS_WRITES) -> bool:
    """True when final-docs may start together with the audits: the stage diff (base..work branch) holds no file
    the docs writer edits. An unreadable or empty diff keeps them serial."""
    names = gitx.try_text(
        audit_dir, "-c", "core.quotepath=off", "diff", "-M", "--name-only", f"{audit_base(a, cfg)}...{stage_work_branch(a, cfg)}"
    ).splitlines()
    return bool(names) and not docs_overlap(writes, names)
