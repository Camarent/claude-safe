"""The retry writer of the fixer hook: runs `orch.py retry` for the step of a fixed ask, so the retry event exists when the fixer session did not write it.

The subprocess runner is injected (the composition root passes the default through fixer_launch), so tests stub the orch call.
"""

import os
import subprocess
import sys
from collections.abc import Callable

from pipeline.configuration import (
    FIXER_RETRY_EXIT_REASON,
    ORCH_DIR_FLAG,
    ORCH_NOTE_FLAG,
    ORCH_RETRY_CMD,
    ORCH_SCRIPT,
    ORCH_STEP_FLAG,
    WORK_DIR,
)
from pipeline.util import TOOLS

RetryRunner = Callable[..., subprocess.CompletedProcess]  # subprocess.run-like: argv, cwd, capture_output, text, check -> CompletedProcess


def stage_name_of(cwd: str, folder: str) -> str:
    """-> the NAME `orch retry` takes for FOLDER, a stage or phase folder below CWD/WORK_DIR (e.g. `feat` or `feat/phases/01`)."""
    return os.path.relpath(folder, os.path.join(cwd, WORK_DIR))


def retry_step_in(cwd: str, run: RetryRunner = subprocess.run) -> Callable[[str, str, str], tuple[bool, str]]:
    """The retry writer of the working directory CWD: -> a callable (folder, ask, note) that runs `orch.py retry` for the step ASK.

    It returns (True, "") when orch exits 0. Otherwise (False, reason): the last non-empty stderr line of the run, or the exit code when orch wrote none.
    """

    def retry(folder: str, ask: str, note: str) -> tuple[bool, str]:
        argv = [
            sys.executable,
            "-I",
            os.path.join(TOOLS, ORCH_SCRIPT),
            ORCH_RETRY_CMD,
            stage_name_of(cwd, folder),
            ORCH_STEP_FLAG,
            ask,
            ORCH_NOTE_FLAG,
            note,
            ORCH_DIR_FLAG,
            cwd,
        ]
        done = run(argv, cwd=cwd, capture_output=True, text=True, check=False)
        if done.returncode == 0:
            return True, ""
        lines = [line.strip() for line in (done.stderr or "").splitlines() if line.strip()]
        return False, lines[-1] if lines else FIXER_RETRY_EXIT_REASON.format(code=done.returncode)

    return retry
