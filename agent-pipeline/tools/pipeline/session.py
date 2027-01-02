"""The claude session: the session function that runs one model session on the claude command (the claude-only session). It builds on the
claude module: the command, the usage parse and the limit wait live there. routed_session.session wraps it; the entry points inject that one."""

import os
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple

from . import claude
from .configuration import (
    CLAUDE_PROVIDER,
    ENV_AGENT_KIND,
    ENV_PLAN_FOLDER,
    ENV_REPORT_FILE,
    ENV_REPORT_STEP,
    ENV_SCRATCH_DIR,
    LIMIT_RECHECK_S,
    LIMIT_WAIT_MAX_S,
    SESSION_TIMEOUT_RESULT,
)
from .configuration.verdicts import ARCHITECT


@dataclass(frozen=True, slots=True)
class SessionOptions:
    """The keyword options of a session (see session and routed_session.session). Any other keyword raises TypeError."""

    done_file: str | None = None
    env_extra: Mapping[str, str] | None = None
    pgid_file: str | None = None
    sleep: Callable = time.sleep
    now: Callable = time.time
    role: str | None = None
    tier: int | None = None
    vibe: Mapping[str, Any] | None = None
    on_limit: Callable | None = None
    probe: Callable | None = None


class _Run(NamedTuple):
    """What one session run needs besides its args (see session); on_limit: the hook called at a usage limit (see session); probe: see limit_sleep."""

    timeout: float
    done_file: str | None
    env_extra: dict
    pgid_file: str | None
    sleep: Callable
    now: Callable
    token: str
    on_limit: Callable | None
    probe: Callable | None
    limit_text: str = ""  # names the setting behind the timeout; "" when the caller set the timeout


def _claude_model(args) -> str:
    """-> the value of `--model` in the claude ARGS, "" when none."""
    return args[args.index("--model") + 1] if "--model" in args else ""


def _model_ran(res) -> str:
    """-> the model that cost most in the claude answer RES, for a session whose agent file sets the model; "" when the answer names none."""
    used = res.get("modelUsage") or {}
    return max(used, key=lambda name: (used[name] or {}).get("costUSD") or 0, default="")


def _claude_usage(res, args, run) -> dict[str, Any]:
    """-> the usage dict of a claude run RES of ARGS: its guard rows come from the stage scratch log of RUN."""
    out = claude.usage(res, claude.guard_rows(run.env_extra.get(ENV_SCRATCH_DIR, ""), run.token), turn_cap=claude.max_turns_of(args))
    out.update(provider=CLAUDE_PROVIDER, model=_claude_model(args) or _model_ran(res))
    return out


def _claude_session(args, cwd, run) -> dict[str, Any]:
    """The claude run of ARGS in the usage-limit loop (see session). At a usage limit the run asks RUN.on_limit for another answer, else it waits for the reset."""
    waited = 0.0
    while True:
        extra = {k: v for k, v in (("done_file", run.done_file), ("env_extra", run.env_extra), ("pgid_file", run.pgid_file)) if v}
        res = claude.run_claude(args, cwd, run.timeout, **extra)
        if run.limit_text and res.get("result") == SESSION_TIMEOUT_RESULT:
            res = {**res, "result": f"{SESSION_TIMEOUT_RESULT}: {run.limit_text}"}
        if res.get("stopped"):
            return _claude_usage(res, args, run)
        lw = claude.limit_wait(res, run.now())
        # its report stands when the limit came after it: every attempt starts without one (report_input.start_clean)
        if lw is None or (run.done_file and claude.report_done(run.done_file)):
            return _claude_usage(res, args, run)
        other = run.on_limit(res) if run.on_limit else None
        if other is not None:
            return other
        if waited + lw.seconds > LIMIT_WAIT_MAX_S:
            return _claude_usage(res, args, run)
        print(f"wave: usage limit hit ({res.get('result')!r}); waiting {lw.seconds / 60:.0f} min, then running the session again", file=sys.stderr, flush=True)
        waited += claude.limit_sleep(lw, run.sleep, run.now, LIMIT_RECHECK_S, run.probe)


def session(args, cwd, timeout=None, **options) -> dict[str, Any]:
    """Run one session on the claude command (timeout default claude.default_limit; done_file, pgid_file: see run_claude). -> usage dict.
    The keyword options are the fields of SessionOptions (an unknown keyword raises TypeError).
    This is the claude-only session: it starts no other provider. ROLE, TIER and VIBE are the route of the session, which only the routed session
    (routed_session.session, the one the entry points inject) reads; here they are accepted so both sessions have one signature, and ignored.
    A usage-limit notice as the result is not a failure of the task: ON_LIMIT(res) may return another answer (the routed session runs the role on the fallback
    provider); with no answer, wait for the printed reset time in LIMIT_RECHECK_S slices and run the session again (at most LIMIT_WAIT_MAX_S in all).
    PROBE (optional, no args -> bool) runs after each wait slice; True ends the wait early and the session runs again (see limit_sleep).
    SLEEP and NOW are the clock of the wait (tests inject fakes)."""
    opts = SessionOptions(**options)
    env_extra, token = claude.denial_env(opts.env_extra)
    seconds, limit = claude.default_limit(cwd) if timeout is None else (timeout, "")
    run = _Run(
        seconds,
        opts.done_file,
        env_extra,
        opts.pgid_file,
        opts.sleep,
        opts.now,
        token,
        opts.on_limit,
        opts.probe,
        limit,
    )
    return _claude_session(args, cwd, run)


def plan_env(agent: str, folder: str) -> dict[str, str]:
    """-> the env that names the plan FOLDER of a session of AGENT; {} for an agent that writes no plan."""
    return {ENV_PLAN_FOLDER: os.path.abspath(folder)} if agent == ARCHITECT else {}


def report_env(agent: str, path: str, step: str = "") -> dict[str, str]:
    """-> the env that lets a session of AGENT write the report of STEP at PATH with cs-report, and no other file."""
    return {ENV_AGENT_KIND: agent, ENV_REPORT_FILE: os.path.abspath(path), ENV_REPORT_STEP: step}


def session_of(a):
    """-> the session function of the run or args A: the one an entry point injected (a.session), else the claude-only `session`.
    The real run's entry point (wave.py, plan.py) injects the routed session; a test that does not inject gets the claude command only."""
    return getattr(a, "session", None) or session
