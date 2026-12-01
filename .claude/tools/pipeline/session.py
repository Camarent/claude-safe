"""Session routing: one `session` call runs on the claude path (usage-limit loop) or, for a route row on another provider, through provider_vibe.

The claude helpers (run_claude, usage, limit_wait) are read through the claude module at call time, so tests that patch them on claude keep working; claude.py reaches `session` lazily (its module __getattr__), so the two modules import in either order."""

import sys
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any, NamedTuple

from . import claude, providers
from .configuration import CLAUDE_PROVIDER, ENV_DENIAL_SESSION, ENV_SCRATCH_DIR, LIMIT_WAIT_MAX_S, tool_setting


class _Run(NamedTuple):
    """What one session run needs besides its args (see session); allow_vibe False: the run is the rerun of a failed vibe run, no second provider."""

    timeout: float
    done_file: str | None
    env_extra: dict
    pgid_file: str | None
    sleep: Callable
    now: Callable
    token: str
    role: str | None
    tier: str | None
    vibe: dict
    allow_vibe: bool


def _claude_model(args) -> str:
    """-> the value of `--model` in the claude ARGS, "" when none."""
    return args[args.index("--model") + 1] if "--model" in args else ""


def _claude_usage(res, args, run) -> dict[str, Any]:
    """-> the usage dict of a claude run RES of ARGS: its guard rows come from the stage scratch log of RUN."""
    out = claude.usage(res, claude.guard_rows(run.env_extra.get(ENV_SCRATCH_DIR, ""), run.token))
    out.update(provider=CLAUDE_PROVIDER, model=_claude_model(args))
    return out


def _vibe_session(row, args, cwd, run) -> dict[str, Any]:
    """One vibe run of the session ARGS on ROW -> the usage dict of provider_vibe.run; the prompt is the last of ARGS (claude_args)."""
    from . import provider_vibe  # lazy: provider_vibe imports this module

    opts = dict(run.vibe)
    agent_tools = opts.pop("agent_tools", ())
    return provider_vibe.run(row, args[-1], cwd, run.timeout, run.env_extra, agent_tools, shape=claude.usage, **opts)


def _claude_session(args, cwd, run) -> dict[str, Any]:
    """The claude run of ARGS in the usage-limit loop (see session). At a usage limit the run goes to the fallback provider's row
    when RUN.allow_vibe and PROVIDER_FALLBACK names one, else it waits for the reset."""
    waited = 0.0
    while True:
        extra = {k: v for k, v in (("done_file", run.done_file), ("env_extra", run.env_extra), ("pgid_file", run.pgid_file)) if v}
        res = claude.run_claude(args, cwd, run.timeout, **extra)
        if res.get("stopped"):
            return _claude_usage(res, args, run)
        lw = claude.limit_wait(res, run.now())
        if lw is None:
            return _claude_usage(res, args, run)
        frow = providers.fallback_route(run.role, run.tier, CLAUDE_PROVIDER, datetime.now().date()) if run.allow_vibe else None
        if frow is not None:
            print(f"wave: usage limit hit ({res.get('result')!r}); running the session on {frow['provider']} now", file=sys.stderr, flush=True)
            return {**_vibe_session(frow, args, cwd, run), "fallback": "usage-limit"}
        if waited + lw.seconds > LIMIT_WAIT_MAX_S:
            return _claude_usage(res, args, run)
        print(f"wave: usage limit hit ({res.get('result')!r}); waiting {lw.seconds / 60:.0f} min, then running the session again", file=sys.stderr, flush=True)
        waited += claude._limit_sleep(lw, run.sleep, run.now, tool_setting("LIMIT_RECHECK_S"))


def session(
    args, cwd, timeout=None, done_file=None, env_extra=None, pgid_file=None, sleep=time.sleep, now=time.time, role=None, tier=None, vibe=None
) -> dict[str, Any]:
    """Run one session (timeout default WAVE_TIMEOUT; done_file, pgid_file: see run_claude). -> usage dict.
    ROLE, TIER: the route of the session (providers.route). A row on a provider other than claude runs the session through provider_vibe
    with the kwargs VIBE (agent_tools, base, allowed_paths, allow_claude, vibe_cmd, sleep); a clean vibe failure reruns it once on claude (fallback 'vibe-failed').
    A usage-limit notice as the result is not a failure of the task: when PROVIDER_FALLBACK names an enabled provider with a row for the role, the session runs
    once on it (fallback 'usage-limit'); else wait for the printed reset time in LIMIT_RECHECK_S slices and run the session again (at most LIMIT_WAIT_MAX_S in all).
    SLEEP and NOW are the clock of the wait (tests inject fakes)."""
    token = uuid.uuid4().hex  # the scratch log is shared by the stage and its sessions run in parallel: denial_log.py stamps each row with the token, so only this session's rows name its denials
    env_extra = {**(env_extra or {}), ENV_DENIAL_SESSION: token}
    run = _Run(claude.default_timeout() if timeout is None else timeout, done_file, env_extra, pgid_file, sleep, now, token, role, tier, dict(vibe or {}), True)
    row = _route_row(role, tier)
    if row is None:
        return _claude_session(args, cwd, run)
    res = _vibe_session(row, args, cwd, run)
    if not res.get("clean_failure"):
        return res
    print(f"wave: vibe run failed cleanly ({res.get('error')!r}); running the session again on claude", file=sys.stderr, flush=True)
    return {**_claude_session(args, cwd, run._replace(allow_vibe=False)), "fallback": "vibe-failed"}


def _route_row(role, tier):
    """-> the route row that ROLE at TIER runs on when it is not the claude provider; None for the claude path (also when ROLE is None)."""
    if role is None:
        return None
    row = providers.route(role, tier, datetime.now().date())
    return None if row["provider"] == CLAUDE_PROVIDER else row
