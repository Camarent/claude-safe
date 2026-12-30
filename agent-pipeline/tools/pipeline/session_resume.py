"""A claude run that goes on in an earlier session: its arguments, and a usage that counts this run alone."""

from typing import Any

from . import claude, session_totals

RESUME_FLAG = "--resume"


def resume_args(args, session_id, note) -> list[str]:
    """-> claude ARGS that go on in SESSION_ID, with NOTE before the prompt (the last argument)."""
    split = args.index("--")
    return [*args[:split], RESUME_FLAG, session_id, "--", note + args[-1]]


def resumed_session(args) -> str:
    """-> the session id claude ARGS go on in, "" for a fresh session."""
    head = args[: args.index("--")] if "--" in args else args
    return head[head.index(RESUME_FLAG) + 1] if RESUME_FLAG in head else ""


def session_counts(session_id) -> dict[str, dict]:
    """-> what the transcript of SESSION_ID holds so far: its tool calls, search calls and totals."""
    return {"tools": claude.tool_counts(session_id), "search": claude.search_counts(session_id), "totals": session_totals.totals_of(session_id)}


def since(out, res, before) -> dict[str, Any]:
    """-> usage OUT of result RES without the counts BEFORE (session_counts) of the session it went on in: the transcript holds the earlier runs too."""
    new: dict[str, Any] = {key: {k: n for k, v in out[key].items() if (n := v - before[key].get(k, 0)) > 0} for key in ("tools", "search")}
    if claude.segmented(res):
        new.update({k: out[k] - v for k, v in before["totals"].items() if k != "seconds"})
        new["seconds"] = round((res.get("duration_ms") or 0) / 1000, 1)
    return {**out, **new}
