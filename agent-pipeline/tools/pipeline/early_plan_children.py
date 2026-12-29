"""The early planner children this driver started, kept by pid so an exited child is reaped before its pid is read as alive.

A child that exited stays a zombie until its Popen is polled, and a zombie still answers a signal-0 liveness probe. track keeps the
Popen that early_plan_trigger.spawn_planner starts; reap polls it, so a dead planner reads as not alive."""

import subprocess

_children: dict[int, subprocess.Popen] = {}  # pid -> the Popen of each early planner this process started, until it is reaped


def track(child: subprocess.Popen) -> int:
    """Keep CHILD until reap sees it exit; -> its pid."""
    _children[child.pid] = child
    return child.pid


def reap(pid: int) -> None:
    """Poll the tracked child PID: an exited child is reaped and forgotten; a running one, or a pid not tracked here, is left alone."""
    child = _children.get(pid)
    if child is not None and child.poll() is not None:
        del _children[pid]
