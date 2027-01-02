"""The routed session: the session function a real run uses. It sends a role to the provider the router names (providers.route), runs it
through the Mistral Vibe adapter (provider_vibe) when that is not claude, reruns it on claude after a clean vibe failure, and gives a Claude usage
limit to the fallback provider. A provider at its usage limit is skipped until it resets (provider_pause).

This module is the one place that holds the router and the vibe adapter together with the claude session. The entry points wave.py and plan.py (the
composition root) pass `session` to the commands; nothing else imports this module, so a command built without it, a test for example, runs on the
claude command only and cannot start a real vibe run."""

import functools
import os
import sys
from typing import Any

from . import agent_sandbox, claude, gate_hide, gitx, provider_pause, provider_vibe, providers, sandbox_host, vibe_prompt
from . import session as session_mod
from .configuration import (
    CLAUDE_PROVIDER,
    ENV_REPORT_FILE,
    ENV_SCRATCH_DIR,
    ESCALATE,
    VERDICT_PREFIX,
    VIBE_BLOCKED_MARK,
    VIBE_ERROR_KEEP,
    VIBE_LEFT_FILES_MAX,
    VIBE_LEFT_NOTE,
    VIBE_REPORT_ONLY_NOTE,
    VIBE_TURN_CAP_MARK,
    earlier_report_path,
)
from .configuration.limits import SESS_PROVIDER_SKIPPED
from .configuration.sandbox import OPEN_NETWORK_NOTE, SANDBOX_NOTE_KEY, UNBOXED_NOTE
from .secret_mask import masked

NOT_RUN = "not_run"  # key of the result of a session that was not started


def _route_row(role, tier):
    """-> the route row that ROLE at TIER runs on when it is not the claude provider; None for the claude path (also when ROLE is None)."""
    if role is None:
        return None
    row = providers.route(role, tier)
    return None if row["provider"] == CLAUDE_PROVIDER else row


@functools.cache
def _tell(note) -> None:
    """Print NOTE, once per process."""
    print(f"wave: {note}", file=sys.stderr, flush=True)


def _sandbox_of(provider) -> tuple[Any, str, bool]:
    """-> (the sandbox of a session of PROVIDER or None, the note on a missing one, whether the session may run). A host that gives the sandbox but no closed
    network refuses the session; a host that gives no sandbox at all runs it under the text guard."""
    host = sandbox_host.host()
    if host.state == sandbox_host.BOXED:
        return agent_sandbox.entered, "", True
    refused = host.state == sandbox_host.OPEN_NETWORK
    note = (OPEN_NETWORK_NOTE if refused else UNBOXED_NOTE).format(provider=provider, why=host.why)
    _tell(note)
    return None, note, not refused


def _vibe_run(row, args, cwd, timeout, env_extra, vibe) -> dict[str, Any]:
    """One vibe run of the session ARGS on ROW -> the usage dict of provider_vibe.run; vibe_prompt.session_inputs turns ARGS
    (claude.claude_args) into the prompt, tools and read dirs.
    When the host lets no such session run, nothing runs: -> {NOT_RUN: True} and the note. The note on a missing sandbox is in the result under SANDBOX_NOTE_KEY."""
    opts, note = dict(vibe or {}), ""
    if "sandbox" not in opts:
        opts["sandbox"], note, may_run = _sandbox_of(row["provider"])
        if not may_run:
            return {NOT_RUN: True, SANDBOX_NOTE_KEY: note}
    prompt, tools, read_dirs = vibe_prompt.session_inputs(args, cwd, opts.pop("changed_paths", ()), (env_extra or {}).get(ENV_SCRATCH_DIR, ""))
    agent_tools = opts.pop("agent_tools", None) or tools
    res = provider_vibe.run(row, prompt, cwd, timeout, env_extra, agent_tools, shape=claude.usage, read_dirs=read_dirs, **opts)
    return {**res, **_note_of({SANDBOX_NOTE_KEY: note})}


def _note_of(res) -> dict[str, Any]:
    """-> the sandbox note of the session result RES as a result of its own, {} when it has none."""
    return {SANDBOX_NOTE_KEY: res[SANDBOX_NOTE_KEY]} if res.get(SANDBOX_NOTE_KEY) else {}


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


def _head(cwd) -> str:
    """-> the commit HEAD of CWD, "" when it is no git checkout."""
    return gitx.try_text(cwd, "rev-parse", "HEAD").strip()


def _uncommitted(cwd) -> list[str]:
    return [ln[3:] for ln in gitx.try_text(cwd, "status", "--porcelain").splitlines()]


def _left_by(cwd, head, before, report) -> str:
    """-> what a failed run of any role left, one line each: the commits since HEAD, the files of the checkout CWD that are uncommitted,
    those apart that were so BEFORE it, and its REPORT, which the next session finds under earlier_report_path. "" when it left nothing.
    Secrets are masked: the run wrote the commit subjects and the file names."""
    lines = []
    if head:
        files = _uncommitted(cwd)
        lines += [f"- commit {c}" for c in gitx.try_text(cwd, "log", "--format=%h %s", f"{head}..HEAD").splitlines()]
        for what, names in (("uncommitted", [f for f in files if f not in before]), ("uncommitted also before it", [f for f in files if f in before])):
            lines += [f"- {what}: {', '.join(names[:VIBE_LEFT_FILES_MAX])}"] if names else []
    if report and os.path.isfile(report):
        lines.append(f"- its report: {earlier_report_path(report)}")
    return gate_hide.masked("\n".join(lines))


def _fallback_args(args, res, left) -> list[str]:
    """-> the claude ARGS after the failed vibe run RES: the prompt opens with what that run LEFT (VIBE_LEFT_NOTE), or with the report-only note when its
    work is committed and only the report was missing."""
    if res.get("report_only_range"):
        note = VIBE_REPORT_ONLY_NOTE.format(range=res["report_only_range"])
    elif left:
        note = VIBE_LEFT_NOTE.format(error=masked(str(res.get("error") or ""))[:VIBE_ERROR_KEEP], left=left)
    else:
        return args
    return [*args[:-1], f"{note}\n\n{args[-1]}"]


def _failed_fields(res, row) -> dict[str, Any]:
    """-> what the result of the claude run says about the run RES on ROW that failed before it."""
    return {
        **_note_of(res),
        "failed_provider": row["provider"],
        "failed_model": row["model"],
        "vibe_failed_cost": res.get("cost_usd", 0) or 0,  # the failed vibe attempt's cost: the claude row that reran it carries it
        "vibe_failed_turns": res.get("turns", 0) or 0,  # its turns: with none it is no try of a dev (steps_red.rungs_ran)
        "vibe_failure_kind": res.get(
            "failure_kind", ""
        ),  # why it failed (provider_vibe.failure_kind), its error text and wall seconds: the claude row carries them too
        "vibe_failure_error": str(res.get("error") or ""),
        "vibe_failure_seconds": res.get("seconds", 0),
        "vibe_refused": res.get("refused", []),  # every refused call of the failed run, in full
    }


def _used_up(res, pause, row) -> bool:
    """Whether the run RES on ROW ended because the usage of its provider is used up; the provider is then skipped from now on (PAUSE)."""
    if not res.get("clean_failure") or res.get("failure_kind") != provider_vibe.USAGE_LIMIT:
        return False
    pause.start(row["provider"], str(res.get("error") or ""))
    return True


def session(args, cwd, timeout=None, sign_in=None, **options) -> dict[str, Any]:
    """The session.py session signature. ROLE, TIER: the route of the session (providers.route). A row on a provider other than claude runs the session through
    provider_vibe with the kwargs VIBE (agent_tools, base, allowed_paths, allow_claude, vibe_cmd, sleep); a clean vibe failure reruns it once on claude
    (fallback 'vibe-failed'), on the work the vibe run left and with a note that says what it is (_left_by). A Claude usage limit runs the role
    once on the provider PROVIDER_FALLBACK names for it, when that provider is enabled and has a row for the role (fallback 'usage-limit');
    otherwise session.py session waits for the reset.
    A provider whose usage is used up is skipped until it resets; when claude is at its limit too, the session waits for the reset of claude.
    SIGN_IN: vibe_sign_in.kept, which the entry points pass; without it a vibe run knows only the API key."""
    opts = session_mod.SessionOptions(**options)
    role, tier = opts.role, opts.tier
    vibe = {**(opts.vibe or {}), **({"sign_in": sign_in} if sign_in else {})}
    wait = claude.default_timeout(cwd) if timeout is None else timeout
    env, _ = claude.denial_env(opts.env_extra)
    noted: dict[str, Any] = {}  # what the result of the claude run says about a run on the other provider that did not start, or met its limit
    pause = provider_pause.pause_of(env, opts.now)

    def skipped(provider) -> bool:
        if found := pause.active(provider):
            noted[SESS_PROVIDER_SKIPPED] = provider
        return found

    def on_limit(res):
        frow = providers.fallback_route(role, tier, CLAUDE_PROVIDER)
        if frow is None or skipped(frow["provider"]):
            return None
        print(f"wave: usage limit hit ({res.get('result')!r}); running the session on {frow['provider']} now", file=sys.stderr, flush=True)
        res = _vibe_run(frow, args, cwd, wait, env, vibe)
        if res.get(NOT_RUN):
            noted.update(_note_of(res))
            print(f"wave: the session cannot run on {frow['provider']}; it waits for the reset", file=sys.stderr, flush=True)
            return None
        if _used_up(res, pause, frow):  # both are at their limit: no answer, so the session waits for the reset of claude
            noted.update(_failed_fields(res, frow))
            return None
        return {**_escalate_report(res), "fallback": "usage-limit"}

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
    head, before = (_head(cwd), _uncommitted(cwd)) if row else ("", [])
    res = {NOT_RUN: True} if row is None or skipped(row["provider"]) else _vibe_run(row, args, cwd, wait, env, vibe)
    if row is None or res.get(NOT_RUN):
        noted.update(_note_of(res))
        done = session_mod.session(args, cwd, on_limit=on_limit, **claude_run)
        return {**done, **noted} if noted else done
    if not res.get("clean_failure"):
        return res
    _used_up(res, pause, row)
    print(f"wave: vibe run failed cleanly ({res.get('error')!r}); running the session again on claude", file=sys.stderr, flush=True)
    # the edits of the failed run stay: in the stored runs claude went on from them to a DONE in 45 of 52 capped dev runs
    left = _left_by(cwd, head, before, (opts.env_extra or {}).get(ENV_REPORT_FILE, ""))
    return {**session_mod.session(_fallback_args(args, res, left), cwd, **claude_run), "fallback": "vibe-failed", **_failed_fields(res, row)}
