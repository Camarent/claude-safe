"""An examiner runs project code in the main checkout, where no write guard stands. What changed there while it ran is named, because the next merge refuses a
dirty checkout. Nothing is removed: another session or a person may have made the change."""

import contextlib
import subprocess
import sys
from collections.abc import Generator

from . import merge_commit, util
from .configuration import EV_CHECKOUT_DIRTY, WORK_DIR, project, repo_dir
from .configuration.verdicts import EXAMINER


@contextlib.contextmanager
def edits_named(c, d) -> Generator[None]:
    """Around the session of dispatch D of run C: when an examiner ran, one stderr line and one EV_CHECKOUT_DIRTY event name the paths that became dirty."""
    if d["agent"] != EXAMINER:
        yield
        return
    repo = repo_dir(c.dir, project(c.dir))
    before = _dirty(repo)
    try:
        yield
    finally:
        left = sorted(_dirty(repo) - before)
        if left:
            util.append_event(c.log, {"ev": EV_CHECKOUT_DIRTY, "id": d["id"], "files": left})
            print(f"wave: the checkout changed while {d['id']} ran, the next merge refuses it: {', '.join(left)}", file=sys.stderr, flush=True)


def _dirty(repo: str) -> set[str]:
    """-> the changed paths of REPO outside the pipeline's own work folder; none when git cannot read it."""
    try:
        return {p for p in merge_commit.dirty_paths(repo, []) if not p.startswith(f"{WORK_DIR}/")}
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return set()
