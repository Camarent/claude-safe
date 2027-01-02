"""The scratch folder of a stage, and scratch dirs named `<prefix><pid>-<random>` (qrun TMPDIR): the pid in the name tells the leftover of a dead process
from the dir of a live one."""

import contextlib
import os
import shutil
import tempfile
from collections.abc import Generator

from .configuration.layout import SCRATCH_DIR
from .configuration.limits import QRUN_TMP_MAX_PATH, QRUN_TMP_PREFIX


def stage_scratch(stage_dir: str) -> str:
    """-> the absolute scratch folder of the stage or plan in STAGE_DIR: the one its briefs name and its sessions may run their own scripts from. Created."""
    folder = os.path.join(os.path.abspath(stage_dir), SCRATCH_DIR)
    os.makedirs(folder, exist_ok=True)
    return folder


def own_scratch(stage_dir: str, run_dir: str) -> str:
    """-> the folder of stage_scratch for a session that works in RUN_DIR, "" when a link leads it out of RUN_DIR: the session may not write there, so it gets
    no script permission either. Creates nothing."""
    folder = os.path.join(os.path.abspath(stage_dir), SCRATCH_DIR)
    return folder if os.path.realpath(folder).startswith(os.path.realpath(run_dir) + os.sep) else ""


def made_scratch(stage_dir: str, run_dir: str) -> str:
    """-> own_scratch, created when the session gets one."""
    return stage_scratch(stage_dir) if own_scratch(stage_dir, run_dir) else ""


def owner_pid(name, prefix) -> int | None:
    """-> the pid in NAME (`<prefix><pid>-...`), or None when NAME has another shape."""
    if not name.startswith(prefix):
        return None
    head = name[len(prefix) :].split("-", 1)[0]
    return int(head) if head.isdigit() and int(head) > 0 else None


def pid_alive(pid) -> bool:
    """True while PID exists (also when another user owns it: it is still not ours to remove)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def dead_owner_dirs(root, prefix) -> list[str]:
    """-> paths of real dirs in ROOT named `<prefix><pid>-...` whose pid is no longer alive; [] when ROOT cannot be listed."""
    out = []
    with contextlib.suppress(OSError):
        for e in os.scandir(root):
            pid = owner_pid(e.name, prefix)
            if pid is not None and e.is_dir(follow_symlinks=False) and not pid_alive(pid):
                out.append(e.path)
    return out


def new_scratch_dir(base, prefix, max_path) -> str:
    """-> a fresh dir `<prefix><pid>-<random>` under BASE when BASE is writable and the path fits MAX_PATH (AF_UNIX socket paths must stay short), else under the tempfile default dir. The caller removes it."""
    name_prefix = f"{prefix}{os.getpid()}-"
    if os.path.isdir(base) and os.access(base, os.W_OK):
        d = tempfile.mkdtemp(prefix=name_prefix, dir=base)
        if len(d) <= max_path:
            return d
        shutil.rmtree(d, ignore_errors=True)  # too long for a socket path: not used
    return tempfile.mkdtemp(prefix=name_prefix)


@contextlib.contextmanager
def run_tmpdir(base, prefix=QRUN_TMP_PREFIX, max_path=QRUN_TMP_MAX_PATH) -> Generator[str]:
    """-> the TMPDIR of one gate run, from new_scratch_dir: removed whole when the block ends, also when it raises."""
    d = new_scratch_dir(base, prefix, max_path)
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)
