#!/usr/bin/env python3
"""The background build of the vectors `lp find` ranks with: python3 -I vector_build.py ROOT, under the python that has the embedding library.

start(root) runs it detached: in a session of its own, so the end of a driver, an agent or the search server does not stop it, and at the lowest
priority. One build runs per host. It stops when memory gets short; finished batches stay, and the next search or `lp index` starts it again."""

import contextlib
import fcntl
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import ASK_BUILD_LOCK, ASK_VENV_PY, ENV_ASK_PY, SEARCH_MIN_FREE_MB
from pipeline.run_memory import free_mb

from search import ask_index

LOWEST_PRIORITY = 19


def enough_memory() -> bool:
    """True when the host has memory to spare for a build."""
    return free_mb() >= SEARCH_MIN_FREE_MB


@contextlib.contextmanager
def _only_build():
    """Gives True while this process holds the build lock of the host, False when another build has it."""
    os.makedirs(os.path.dirname(ASK_BUILD_LOCK), exist_ok=True)
    with open(ASK_BUILD_LOCK, "a", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def start(root) -> str:
    """Start the build for ROOT and return at once -> what becomes of the missing vectors, for the user; "" without the embedding library."""
    py = os.environ.get(ENV_ASK_PY, ASK_VENV_PY)
    if not os.path.exists(py):
        return ""
    if not enough_memory():
        return "not started: too little free memory"
    with _only_build() as free:
        if not free:
            return "a build is already running on this host"
    with open(os.path.join(root, ".code-index", "vectors.log"), "w", encoding="utf-8") as log:
        subprocess.Popen([py, "-I", os.path.abspath(__file__), root], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    return "being built in the background"


def main(root) -> int:
    os.nice(LOWEST_PRIORITY)
    with _only_build() as mine:
        if not mine or not ask_index.has_index(root):
            return 0
        with contextlib.closing(ask_index.connect(root)) as con:
            done, left = ask_index.embed_pending(con, root, enough_memory)
    print(f"embedded {done} chunks, {left} left")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
