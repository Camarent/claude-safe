"""The claude session: the session function that runs one model session on the claude command (the claude-only session). It builds on the
claude module: the command, the usage parse and the limit wait live there. routed_session.session wraps it; the entry points inject that one."""

import sys
import time
from collections.abc import Callable
from typing import Any, NamedTuple

from . import claude
from .configuration import CLAUDE_PROVIDER, ENV_SCRATCH_DIR, LIMIT_WAIT_MAX_S


class _Run(NamedTuple):
    """What one session run needs besides its args (see session); on_limit: the hook called at a usage limit (see session); probe: see _limit_sleep."""

    timeout: float
    done_file: str | None
    env_extra: dict
    pgid_file: str | None
    sleep: Callable
    now: Callable
    token: str
    on_limit: Callable | None
    probe: Callable | None


def _claude_model(args) -> str:
    """-> the value of `--model` in the claude ARGS, "" when none."""
    return args[args.index("--model") + 1] if "--model" in args else ""


def _claude_usage(res, args, run) -> dict[str, Any]:
    """-> the usage dict of a claude run RES of ARGS: its guard rows come from the stage scratch log of RUN."""
    out = claude.usage(res, claude.guard_rows(run.env_extra.get(ENV_SCRATCH_DIR, ""), run.token), turn_cap=claude.max_turns_of(args))
    out.update(provider=CLAUDE_PROVIDER, model=_claude_model(args))
    return out


def _claude_session(args, cwd, run) -> dict[str, Any]:
    """The claude run of ARGS in the usage-limit loop (see session). At a usage limit the run asks RUN.on_limit for another answer, else it waits for the reset."""
    waited = 0.0
    while True:
        extra = {k: v for k, v in (("done_file", run.done_file), ("env_extra", run.env_extra), ("pgid_file", run.pgid_file)) if v}
        res = claude.run_claude(args, cwd, run.timeout, **extra)
        if res.get("stopped"):
            return _claude_usage(res, args, run)
        lw = claude.limit_wait(res, run.now())
        if lw is None:
            return _claude_usage(res, args, run)
        other = run.on_limit(res) if run.on_limit else None
        if other is not None:
            return other
        if waited + lw.seconds > LIMIT_WAIT_MAX_S:
            return _claude_usage(res, args, run)
        print(f"wave: usage limit hit ({res.get('result')!r}); waiting {lw.seconds / 60:.0f} min, then running the session again", file=sys.stderr, flush=True)
        waited += claude._limit_sleep(lw, run.sleep, run.now, claude.tool_setting("LIMIT_RECHECK_S"), run.probe)


def session(
    args,
    cwd,
    timeout=None,
    done_file=None,
    env_extra=None,
    pgid_file=None,
    sleep=time.sleep,
    now=time.time,
    role=None,
    tier=None,
    vibe=None,
    on_limit=None,
    probe=None,
) -> dict[str, Any]:
    """Run one session on the claude command (timeout default WAVE_TIMEOUT; done_file, pgid_file: see run_claude). -> usage dict.
    This is the claude-only session: it starts no other provider. ROLE, TIER and VIBE are the route of the session, which only the routed session
    (routed_session.session, the one the entry points inject) reads; here they are accepted so both sessions have one signature, and ignored.
    A usage-limit notice as the result is not a failure of the task: ON_LIMIT(res) may return another answer (the routed session runs the role on the fallback
    provider); with no answer, wait for the printed reset time in LIMIT_RECHECK_S slices and run the session again (at most LIMIT_WAIT_MAX_S in all).
    PROBE (optional, no args -> bool) runs after each wait slice; True ends the wait early and the session runs again (see _limit_sleep).
    SLEEP and NOW are the clock of the wait (tests inject fakes)."""
    env_extra, token = claude.denial_env(env_extra)
    run = _Run(claude.default_timeout() if timeout is None else timeout, done_file, env_extra, pgid_file, sleep, now, token, on_limit, probe)
    return _claude_session(args, cwd, run)


def session_of(a):
    """-> the session function of the run or args A: the one an entry point injected (a.session), else the claude-only `session`.
    The real run's entry point (wave.py, plan.py) injects the routed session; a test that does not inject gets the claude command only."""
    return getattr(a, "session", None) or session
