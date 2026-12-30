"""The docs writer edits the main checkout. A session cut at its turn cap or time limit leaves edits there that a fallback session does not know of,
and the next merge refuses the dirty checkout. So the docs files a docs session left changed are committed when it ends, whatever its verdict."""

import contextlib
import sys
from collections.abc import Generator

from . import gitx, merge_commit
from .configuration import CLAUDE_FILE, DOCS_LEFT_SUBJECT, README_DOC, project, repo_dir
from .configuration.verdicts import DOCS_WRITER


def _is_doc(path: str, docs_dir: str) -> bool:
    root = docs_dir.strip("/")
    return path in (CLAUDE_FILE, README_DOC) or bool(root and path.startswith(root + "/"))


@contextlib.contextmanager
def no_edits_left(c, d) -> Generator[None]:
    """Around the session of dispatch D of run C: commit the docs files a docs-writer session left changed. A file that was changed before the session
    (someone's own work) and a file outside the docs stay as they are. A refused commit is one stderr line: the merge names the dirt, as before."""
    if d["agent"] != DOCS_WRITER:
        yield
        return
    cfg = project(c.dir)
    repo = repo_dir(c.dir, cfg)
    before = set(merge_commit.dirty_paths(repo, []))
    try:
        yield
    finally:
        left = sorted(p for p in set(merge_commit.dirty_paths(repo, [])) - before if _is_doc(p, str(cfg.get("docs_dir") or "")))
        if left:
            gitx.try_run(repo, "add", "-A", "--", *left)
            done = gitx.try_run(repo, "commit", "-q", "-m", DOCS_LEFT_SUBJECT.format(step=d["id"]), "--", *left)
            ok = done is not None and done.returncode == 0
            print(f"wave: docs step {d['id']} left edits, {'committed' if ok else 'NOT committed'}: {', '.join(left)}", file=sys.stderr, flush=True)
