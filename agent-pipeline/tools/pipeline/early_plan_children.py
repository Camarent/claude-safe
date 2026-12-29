"""The early planner children a driver started, kept by pid so an exited child is reaped before its pid is read as alive.

A child that exited stays a zombie until its Popen is polled, and a zombie still answers a signal-0 liveness probe. The composition
root (cli_feature) builds one PlannerChildren per run: track keeps the Popen that early_plan_trigger.spawn_planner starts, reap polls
it in the recheck, so a dead planner reads as not alive."""

import subprocess


class PlannerChildren:
    """The planner children of one driver run that are not reaped yet."""

    def __init__(self) -> None:
        self._children: dict[int, subprocess.Popen] = {}  # pid -> Popen

    def track(self, child: subprocess.Popen) -> int:
        """Keep CHILD until reap sees it exit; -> its pid."""
        self._children[child.pid] = child
        return child.pid

    def reap(self, pid: int) -> None:
        """Poll the tracked child PID: an exited child is reaped and forgotten; a running one, or a pid not tracked here, is left alone."""
        child = self._children.get(pid)
        if child is not None and child.poll() is not None:
            del self._children[pid]
