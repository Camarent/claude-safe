"""Temp dirs that are removed when the test ends, so a suite run leaves nothing in the temp dir."""

import os
import shutil
import sys
import tempfile
import unittest
from types import FrameType

# Short base for AF_UNIX socket dirs: a qrun TMPDIR under the job worktree makes the socket path exceed the 108-byte limit.
SHORT_SOCK_BASE = "/tmp"


def _register(fn, *args, **kwargs) -> None:
    """Run fn(*args) when the calling test ends (caller's `self` TestCase), else when its module's tests end."""
    frame: FrameType | None = sys._getframe(2)
    try:
        while frame is not None:
            case = frame.f_locals.get("self")
            if isinstance(case, unittest.TestCase):
                case.addCleanup(fn, *args, **kwargs)
                return
            frame = frame.f_back
    finally:
        del frame
    unittest.addModuleCleanup(fn, *args, **kwargs)


def tracked_mkdtemp(*args, **kwargs) -> str:
    """tempfile.mkdtemp(...), removed when the calling test ends."""
    d = tempfile.mkdtemp(*args, **kwargs)
    _register(shutil.rmtree, d, ignore_errors=True)
    return d


def tracked_tmpdir(*args, **kwargs) -> tempfile.TemporaryDirectory:
    """tempfile.TemporaryDirectory(...), cleaned up when the calling test ends."""
    t = tempfile.TemporaryDirectory(*args, **kwargs)
    _register(t.cleanup)
    return t


def new_tmp_leaks(before: set[str], suffixes: tuple[str, ...], skip_prefix: str) -> set[str]:
    """Names new in the temp dir since `before` (a listdir set), ending in `suffixes`; names starting with `skip_prefix` are not leaks."""
    names = set(os.listdir(tempfile.gettempdir())) - before
    return {n for n in names if n.endswith(suffixes) and not (skip_prefix and n.startswith(skip_prefix))}
