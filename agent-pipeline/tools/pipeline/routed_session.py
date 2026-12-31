"""The routed session: the session function a real run uses. It sends a role to the provider the router names (providers.route), runs it
through the Mistral Vibe adapter (provider_vibe) when that is not claude, reruns it on claude after a clean vibe failure, and gives a Claude usage
limit to the fallback provider.

This module is the one place that holds the router and the vibe adapter together with the claude session. The entry points wave.py and plan.py (the
composition root) pass `session` to the commands; nothing else imports this module, so a command built without it, a test for example, runs on the
claude command only and cannot start a real vibe run."""

import sys
from typing import Any

from . import claude, provider_vibe, providers, vibe_prompt, vibe_sandbox
from . import session as session_mod
from .configuration import CLAUDE_PROVIDER, ENV_SCRATCH_DIR, ESCALATE, VERDICT_PREFIX, VIBE_BLOCKED_MARK, VIBE_REPORT_ONLY_NOTE, VIBE_TURN_CAP_MARK


def _route_row(role, tier):
    """-> the route row that ROLE at TIER runs on when it is not the claude provider; None for the claude path (also when ROLE is None)."""
    if role is None:
        return None
    row = providers.route(role, tier)
    return None if row["provider"] == CLAUDE_PROVIDER else row


def _vibe_run(row, args, cwd, timeout, env_extra, vibe) -> dict[str, Any]:
    """One vibe run of the session ARGS on ROW -> the usage dict of provider_vibe.run; vibe_prompt.session_inputs turns ARGS (claude.claude_args) into the prompt, tools and read dirs."""
    opts = dict(vibe or {})
    prompt, tools, read_dirs = vibe_prompt.session_inputs(args, cwd, opts.pop("changed_paths", ()), (env_extra or {}).get(ENV_SCRATCH_DIR, ""))
    agent_tools = opts.pop("agent_tools", None) or tools
    opts.setdefault(
        "sandbox", vibe_sandbox.entered if vibe_sandbox.usable() else None
    )  # one try per process decides; without it the text guard bounds the session
    return provider_vibe.run(row, prompt, cwd, timeout, env_extra, agent_tools, shape=claude.usage, read_dirs=read_dirs, **opts)


def _escalate_report(res) -> dict[str, Any]:
    """-> RES unchanged unless it is a clean vibe failure whose error or result text starts with VIBE_BLOCKED_MARK (a usage-limit fallback run the stop hook
    ended) or VIBE_TURN_CAP_MARK (a run that hit max_turns with no final answer or report): that one gets a report of verdict ESCALATE and the failure text
    as the reason, written as VERDICT_PREFIX + ESCALATE + the text the same way driver.py builds a verdict report, so the driver writes `result` to the
    dispatch report and the step retries instead of the lead being asked.
    Any other RES (a crash, retries spent, no export, config error) comes back unchanged."""
    text = str(res.get("error") or res.get("result") or "")
    if not res.get("clean_failure") or not text.startswith((VIBE_BLOCKED_MARK, VIBE_TURN_CAP_MARK)):
        return res
    return {**res, "result": f"{VERDICT_PREFIX}{ESCALATE}\n{text}"}


def session(args, cwd, timeout=None, **options) -> dict[str, Any]:
    """The session.py session signature. ROLE, TIER: the route of the session (providers.route). A row on a provider other than claude runs the session through
    provider_vibe with the kwargs VIBE (agent_tools, base, allowed_paths, allow_claude, vibe_cmd, sleep); a clean vibe failure reruns it once on claude
    (fallback 'vibe-failed'). A Claude usage limit runs the role once on the provider PROVIDER_FALLBACK names for it, when that provider is enabled and has a
    row for the role (fallback 'usage-limit'); otherwise session.py session waits for the reset."""
    opts = session_mod.SessionOptions(**options)
    role, tier, vibe = opts.role, opts.tier, opts.vibe
    wait = claude.default_timeout(cwd) if timeout is None else timeout
    env, _ = claude.denial_env(opts.env_extra)

    def on_limit(res):
        frow = providers.fallback_route(role, tier, CLAUDE_PROVIDER)
        if frow is None:
            return None
        print(f"wave: usage limit hit ({res.get('result')!r}); running the session on {frow['provider']} now", file=sys.stderr, flush=True)
        return {**_escalate_report(_vibe_run(frow, args, cwd, wait, env, vibe)), "fallback": "usage-limit"}

    claude_run = {
        "timeout": timeout,
        "done_file": opts.done_file,
        "env_extra": opts.env_extra,
        "pgid_file": opts.pgid_file,
        "sleep": opts.sleep,
        "now": opts.now,
        "probe": claude.limit_probe(cwd),
    }
    row = _route_row(role, tier)
    if row is None:
        return session_mod.session(args, cwd, on_limit=on_limit, **claude_run)
    res = _vibe_run(row, args, cwd, wait, env, vibe)
    if not res.get("clean_failure"):
        return res
    print(f"wave: vibe run failed cleanly ({res.get('error')!r}); running the session again on claude", file=sys.stderr, flush=True)
    claude_args = args
    if res.get("report_only_range"):  # the vibe run committed work and still wrote no report: claude writes the report, with the same note
        claude_args = [*args[:-1], f"{VIBE_REPORT_ONLY_NOTE.format(range=res['report_only_range'])}\n\n{args[-1]}"]
    return {
        **session_mod.session(claude_args, cwd, **claude_run),
        "fallback": "vibe-failed",
        "failed_provider": row["provider"],
        "vibe_failed_cost": res.get("cost_usd", 0) or 0,  # the failed vibe attempt's cost: the claude row that reran it carries it
        "vibe_failure_kind": res.get(
            "failure_kind", ""
        ),  # why it failed (provider_vibe.failure_kind), its error text and wall seconds: the claude row carries them too
        "vibe_failure_error": str(res.get("error") or ""),
        "vibe_failure_seconds": res.get("seconds", 0),
        "vibe_refused": res.get("refused", []),  # every refused call of the failed run, in full
    }
