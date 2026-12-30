"""Trap for the test runners: any write of a test process to the real backlog queue file raises PermissionError and changes nothing.

ptest.py names the file in the env var ENV_QUEUE_FILE and ptest_unit.py arms the trap in the child of each test file; tests/conftest.py arms it for a pytest
run.
Stdlib only, so arming it imports no pipeline module before the test does. It sees the writes of the test process itself and the commands it starts (their text,
not what a started script does), and not an open() relative to a folder descriptor: Python reports no folder for it.
"""

import functools
import os
import re
import sys
from collections.abc import Callable

ENV_QUEUE_FILE = "PTEST_QUEUE_FILE"  # the real path of the queue file no test may write; unset or empty: no trap
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
SHELLS = ("sh", "bash", "dash", "zsh", "ksh")
WRITERS = ("cp", "dd", "install", "mv", "perl", "rm", "sed", "shred", "sponge", "tee", "truncate", "unlink")  # programs no test may start on the file
WORD_BREAK = re.compile(r"[\s;&|()<>'\"]+")


def real_queue(folder: str, notes_path: str) -> str:
    """-> the real path of the queue file NOTES_PATH of the main checkout that holds FOLDER (also from a worktree); "" outside a git repo or without git."""
    from pipeline import gitx  # lazy: the test children arm the trap without it (ptest_unit.py loads this file alone)

    common = gitx.try_text(folder, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    return os.path.realpath(os.path.join(os.path.dirname(common), notes_path)) if common else ""


def _path(value: object, dir_fd: object = -1) -> str:
    """-> the real path VALUE names, relative to the folder DIR_FD when that is an open one; "" for a value that is no path (an open file)."""
    if not isinstance(value, (str, bytes, os.PathLike)):
        return ""
    text = os.fsdecode(value)
    if isinstance(dir_fd, int) and dir_fd >= 0 and not os.path.isabs(text):
        text = os.path.join(f"/proc/self/fd/{dir_fd}", text)
    return os.path.realpath(text)


def _is_file(value: object, target: str) -> bool:
    if not isinstance(value, (str, bytes, os.PathLike)):
        return False
    return os.path.basename(os.fsdecode(value)) == os.path.basename(target) and _path(value) == target


def _takes(value: object, dir_fd: object, target: str) -> bool:
    """-> True when the path VALUE is TARGET or a folder above it: moving or removing that folder takes the file away too."""
    path = _path(value, dir_fd)
    return path == target or (bool(path) and target.startswith(path + os.sep))


def _names_file(text: str, cwd: object, target: str) -> bool:
    """-> True when a word of the command TEXT, started in the folder CWD (None: this one), is the path TARGET."""
    folder = os.fsdecode(cwd) if isinstance(cwd, (str, bytes, os.PathLike)) else os.getcwd()
    return any(_is_file(os.path.join(folder, w), target) for w in WORD_BREAK.split(text) if w)


def _command_hits(words: object, cwd: object, target: str) -> bool:
    """-> True when the started command WORDS (an argument list or shell text) names TARGET and is a WRITER program or a shell text with a write in it."""
    parts = words if isinstance(words, (list, tuple)) else [words]
    texts = [os.fsdecode(w) for w in parts if isinstance(w, (str, bytes, os.PathLike))]
    if not texts:
        return False
    text, program = " ".join(texts), os.path.basename(texts[0])
    if program in WRITERS:
        return _names_file(text, cwd, target)
    if len(texts) > 1 and program not in SHELLS:
        return False
    writes = ">" in text or any(os.path.basename(w) in WRITERS for w in WORD_BREAK.split(text))
    return writes and _names_file(text, cwd, target)


def _moves(event: str, values: tuple, target: str) -> bool:
    """-> True when the rename, move or remove EVENT with VALUES takes TARGET, or a folder above it, away or puts a file there."""
    if event in ("os.rename", "shutil.move"):
        fds = values[2:4] if event == "os.rename" else (-1, -1)
        return any(_takes(v, fd, target) for v, fd in zip(values[:2], fds, strict=True))
    return _takes(values[0], values[1] if len(values) > 1 else -1, target)


def _opens_for_write(values: tuple, target: str) -> bool:
    path, mode, flags = values
    writes = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and bool(flags & WRITE_FLAGS))
    return writes and _is_file(path, target)


# per audit event: does a call with VALUES write TARGET? os.replace and os.unlink raise os.rename and os.remove
HITS: dict[str, Callable[[tuple, str], bool]] = {
    "open": _opens_for_write,
    "os.truncate": lambda values, target: _is_file(values[0], target),
    "shutil.copyfile": lambda values, target: _is_file(values[1], target),  # a copy from the file only reads it
    **{event: functools.partial(_moves, event) for event in ("os.rename", "shutil.move", "os.remove", "shutil.rmtree")},
    "subprocess.Popen": lambda values, target: _command_hits(values[1], values[2], target),
    "os.system": lambda values, target: _command_hits(values[0], None, target),
    "os.exec": lambda values, target: _command_hits(values[1], None, target),
    "os.posix_spawn": lambda values, target: _command_hits(values[1], None, target),
}


def arm(target: str) -> None:
    """Refuse every write of this process to the file TARGET (a real path) from now on, and the start of a program that writes it;
    an audit hook cannot be taken off again."""

    def hook(event: str, values: tuple) -> None:
        if event in HITS and HITS[event](values, target):
            raise PermissionError(f"a test wrote the real backlog queue {target} ({event}): give the test its own store in a temp folder")

    sys.addaudithook(hook)
