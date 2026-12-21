"""One cs-plan run per repo at a time: a flock on the repo's plan run lock file, holding the pid and the feature of the run.

A second run on the same repo is refused while the first one holds the lock. The kernel drops the lock when the run dies, so a crashed planner never leaves it taken."""

import os

from .cli_wave_lock import _release_lock, _take_lock
from .configuration import PLAN_RUN_LOCK, WORK_DIR


def lock_path(repo: str) -> str:
    """-> the plan run lock file of the repo checkout REPO (in its WORK_DIR)."""
    return os.path.join(repo, WORK_DIR, PLAN_RUN_LOCK)


def take(repo: str, feature: str) -> str | None:
    """Take the plan run lock of REPO for FEATURE. -> None when taken; else the refusal naming the run that holds it."""
    lock = lock_path(repo)
    os.makedirs(os.path.dirname(lock), exist_ok=True)
    if _take_lock(lock):
        with open(lock, "a", encoding="utf-8") as f:  # the lock file is ours now: add the feature under the pid line
            f.write(f"{feature}\n")
        return None
    return _refusal(lock)


def release(repo: str) -> None:
    """Give back the plan run lock of REPO. A lock this process does not hold is left alone."""
    _release_lock(lock_path(repo))


def _refusal(lock: str) -> str:
    """-> the message that refuses a run while the lock file LOCK is held: the holder's pid and feature, read from the file."""
    try:
        with open(lock, encoding="utf-8") as f:
            pid, _, feature = f.read().partition("\n")
    except FileNotFoundError:
        pid, feature = "", ""
    return (
        f"blocked: another cs-plan run holds the plan run lock ({lock}) for feature {feature.strip() or '?'} (pid {pid.strip() or '?'}); wait for it to finish"
    )
