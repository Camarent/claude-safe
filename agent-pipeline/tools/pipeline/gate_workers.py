"""Test worker cap for the steps the driver starts: `env` gives each step its share of the host CPUs, so `parallel` steps running at once do not each start one test worker per CPU. `jobs_default` is ptest's `--jobs` default: the host cap, lowered by a positive `PIPELINE_TEST_WORKERS`."""

import os
from collections.abc import Mapping

from pipeline.configuration import ENV_TEST_WORKERS, TEST_WORKER_ENV_NAMES


def env(parallel: int, cpus: int | None = None) -> dict[str, str]:
    """-> the env values that set every name of TEST_WORKER_ENV_NAMES to `cpus` // `parallel`, at least 1. `cpus` defaults to the host CPU count (1 when unknown); `parallel` below 1 counts as 1."""
    host_cpus = cpus if cpus is not None else (os.cpu_count() or 1)
    share = str(max(1, host_cpus // max(1, parallel)))
    return dict.fromkeys(TEST_WORKER_ENV_NAMES, share)


def raised(environ: Mapping[str, str], minimum: int, cpus: int | None = None) -> dict[str, str]:
    """-> the env values that lift a positive ENV_TEST_WORKERS below `minimum` (at most `cpus`, default the host CPU count) up to it, for every name of TEST_WORKER_ENV_NAMES; empty when there is nothing to lift."""
    floor = min(minimum, cpus if cpus is not None else (os.cpu_count() or 1))
    if jobs_default(environ, floor) >= floor:
        return {}
    return dict.fromkeys(TEST_WORKER_ENV_NAMES, str(floor))


def jobs_default(environ: Mapping[str, str], cap: int) -> int:
    """-> `cap` unless `environ` sets ENV_TEST_WORKERS to a positive integer; then the smaller of `cap` and that integer. Empty, non-integer, 0 and negative values keep `cap`."""
    try:
        requested = int(environ.get(ENV_TEST_WORKERS, ""))
    except ValueError:
        return cap
    return min(cap, requested) if requested > 0 else cap
