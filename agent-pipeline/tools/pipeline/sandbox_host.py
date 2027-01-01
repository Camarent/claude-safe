"""sandbox_host: what this host gives a sandboxed session, found out with a small sandbox.

host() is asked once per process. BOXED: the whole sandbox. UNBOXED (no program, a host or container that forbids it): none, the text guard alone bounds a
session. OPEN_NETWORK (the host gives no network namespace): no session may run, because its files would be safe and its network open."""

import functools
import os
import subprocess
import tempfile
from typing import NamedTuple

from .configuration.vibe_sandbox import SANDBOX_CMD, SANDBOX_PROBE_TIMEOUT_S, SANDBOX_WHY_MAX
from .vibe_sandbox import BASE_ARGS, NETWORK_ARGS, trial

BOXED, OPEN_NETWORK, UNBOXED = "boxed", "open network", "unboxed"  # the states of a Host


class Host(NamedTuple):
    """STATE: BOXED, OPEN_NETWORK or UNBOXED. WHY: what failed, "" for BOXED."""

    state: str
    why: str = ""


def _refusal(isolation, run) -> str:
    """-> why this host starts no sandbox with the options ISOLATION; "" when it starts one."""
    with tempfile.TemporaryDirectory(prefix="sandbox-probe-") as folder:
        command, written = trial(folder, isolation)
        try:
            done = run(command, capture_output=True, text=True, errors="replace", timeout=SANDBOX_PROBE_TIMEOUT_S, check=False)
        except (OSError, subprocess.SubprocessError) as err:
            return str(err)[:SANDBOX_WHY_MAX]
        if done.returncode:
            return (done.stderr or "").strip()[-SANDBOX_WHY_MAX:] or f"{SANDBOX_CMD} ended with exit code {done.returncode}"
        return "" if all(map(os.path.exists, written)) else "a write inside did not arrive"


def probe(run=subprocess.run) -> Host:
    """-> what this host gives a session. The network namespace is asked for apart from the rest, so that a host without one is told from a host without
    any sandbox. A try that fails is made once more: one bad moment does not decide for the whole process."""

    def refusal(isolation) -> str:
        return _refusal(isolation, run) and _refusal(isolation, run)

    why = refusal((*BASE_ARGS, *NETWORK_ARGS))
    if not why:
        return Host(BOXED)
    return Host(UNBOXED if refusal(BASE_ARGS) else OPEN_NETWORK, why)


@functools.cache
def host() -> Host:
    """probe(), asked once per process: the host does not change under a run."""
    return probe()
