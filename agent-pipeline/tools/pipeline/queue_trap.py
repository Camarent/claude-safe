"""Trap for the test runners: any write of a test process to the real backlog queue file raises PermissionError and changes nothing.

ptest.py names the file in the env var ENV_QUEUE_FILE and ptest_unit.py arms the trap in the child of each test file; tests/conftest.py arms it for a pytest run.
Stdlib only, so arming it imports no pipeline module before the test does. It sees the writes of the test process itself, not of programs it starts.
"""

import os
import subprocess
import sys

ENV_QUEUE_FILE = "PTEST_QUEUE_FILE"  # the real path of the queue file no test may write; unset or empty: no trap
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
PATH_EVENTS = ("os.rename", "os.remove", "os.truncate", "shutil.copyfile", "shutil.move")  # os.replace and os.unlink raise the first two


def real_queue(folder: str, notes_path: str) -> str:
    """-> the real path of the queue file NOTES_PATH of the main checkout that holds FOLDER (also from a worktree); "" outside a git repo or without git."""
    cmd = ["git", "-C", folder, "rev-parse", "--path-format=absolute", "--git-common-dir"]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError:
        return ""
    common = done.stdout.strip()
    return os.path.realpath(os.path.join(os.path.dirname(common), notes_path)) if done.returncode == 0 and common else ""


def _is_file(value: object, target: str) -> bool:
    if not isinstance(value, (str, bytes, os.PathLike)):
        return False
    text = os.fsdecode(value)
    return os.path.basename(text) == os.path.basename(target) and os.path.realpath(text) == target


def arm(target: str) -> None:
    """Refuse every write of this process to the file TARGET (a real path) from now on; an audit hook cannot be taken off again."""

    def hook(event: str, values: tuple) -> None:
        if event == "open":
            path, mode, flags = values
            hit = _is_file(path, target) and (
                (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and bool(flags & WRITE_FLAGS))
            )
        elif event == "shutil.copyfile":
            hit = _is_file(values[1], target)  # a copy from the file only reads it
        else:
            hit = event in PATH_EVENTS and any(_is_file(v, target) for v in values[:2])
        if hit:
            raise PermissionError(f"a test wrote the real backlog queue {target} ({event}): give the test its own store in a temp folder")

    sys.addaudithook(hook)
