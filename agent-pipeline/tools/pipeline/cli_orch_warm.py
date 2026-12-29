"""cli_orch_warm: the background code index warm start that every cli_orch command runs once it is done (warm_index)."""

import os
import subprocess
import sys

from .configuration import ENV_NO_INDEX, WARM_INDEX_EVERY_S
from .util import TOOLS, now, paths


def warm_index(a) -> None:
    """Keep the code search index fresh without anyone waiting for it: at most once a minute, start `local.py index` for the project in the background.
    Cheap when nothing changed (about a second); after a merge or on a new worktree only the changed files are re-read, and vectors come from the shared cache.
    ORCH_NO_INDEX=1 turns it off."""
    tool = os.path.join(TOOLS, "search", "local.py")
    w, _ = paths(a)
    stamp = os.path.join(w, ".index-warm")
    try:
        if os.environ.get(ENV_NO_INDEX) or not os.path.exists(tool) or not os.path.isdir(a.dir):
            return
        if os.path.exists(stamp) and now() - os.path.getmtime(stamp) < WARM_INDEX_EVERY_S:
            return
        os.makedirs(w, exist_ok=True)
        open(stamp, "w").close()
        subprocess.Popen(
            [sys.executable, "-I", tool, "index", "--root", a.dir],
            stdin=subprocess.DEVNULL,
            stdout=open(os.path.join(w, "index.log"), "ab"),  # noqa: SIM115  # handle outlives this function
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError:
        pass  # a missing index only makes search slower, never blocks the stage
