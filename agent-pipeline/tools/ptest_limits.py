"""ptest's own limits, for a run that no qrun started: its share of the host's test workers and the memory limit of one run."""

import os
from collections.abc import Callable
from typing import Any

from pipeline import run_memory, worker_pool
from pipeline.configuration import ENV_TEST_WORKERS, MEMORY_STOP_EXIT
from pipeline.configuration.gate_runs import ENV_WORKERS_HELD


def capped(jobs: int, run: Callable[[int, Callable[[], bool]], Any]) -> tuple[Any, bool]:
    """-> (what RUN(worker count, stopped) gives, whether the memory limit ended the run), run with at most JOBS workers of the pool, at least one; stopped()
    is true once the memory limit ended the run. A qrun around this run holds both limits already."""
    jobs = max(1, jobs)
    if os.environ.get(ENV_WORKERS_HELD):
        return run(jobs, lambda: False), False
    with worker_pool.held(os.environ, wanted=jobs) as env, run_memory.watched(os.getpid()) as stopped:
        return run(worker_pool.granted(env, jobs), stopped.is_set), stopped.is_set()


def worker_env(workers: int | None) -> dict[str, str]:
    """The env values that tell a test file the worker count of its run, so a test run it starts takes no more; empty when the count is not known."""
    return {ENV_TEST_WORKERS: str(workers)} if workers else {}


def not_started(name: str) -> tuple:
    """The result row of a test file that never ran, because the run was stopped at its memory limit."""
    why = "not run: the test run was stopped at its memory limit"
    return 0.0, MEMORY_STOP_EXIT, name, why, why, why
