"""Extra agents requested by file (.work/<stage>/requests/<name>.json): validation and the dispatch it becomes."""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .agents import agent_types
from .briefs_text import tail
from .configuration import (
    BLOCKED,
    DEFAULT_GATED,
    DEFAULT_MAX_OPUS,
    DONE,
    ENV_GATED,
    ENV_MAX_OPUS,
    EV_DISPATCH,
    FAIL,
    METRICS_LOG,
    MODEL_HAIKU,
    MODEL_OPUS,
    MODEL_SONNET,
    ROLES,
    TASKS_FILE,
    project,
)
from .limits import heavy_count, stage_limit
from .util import append_event, read_jsonl

MODELS = {MODEL_HAIKU, MODEL_SONNET, MODEL_OPUS}


def gated() -> set[str]:
    return {x for x in os.environ.get(ENV_GATED, DEFAULT_GATED).split(",") if x}


def _invalid_reason(a, w, r, types):
    """Why a request file is not acceptable (unknown agent, bad model, bad brief); None when it is."""
    if not isinstance(r, dict):
        return "request must be a JSON object"
    agent, model, brief = r.get("agent"), r.get("model"), r.get("brief", "")
    if not isinstance(agent, str) or not re.fullmatch(r"[a-z][a-z0-9-]*", agent) or (types is not None and agent not in types):
        return f"unknown agent {agent!r}"
    if model not in (None, *MODELS):
        return f"bad model {model!r}"
    if not isinstance(brief, str) or not brief:
        return "brief must be an existing file inside .work/<stage>/"
    wr = os.path.realpath(w)
    bp = os.path.realpath(os.path.join(a.dir, brief))
    if not (bp == wr or bp.startswith(wr + os.sep)) or not os.path.isfile(bp):
        return "brief must be an existing file inside .work/<stage>/"
    return None


@dataclass(frozen=True, slots=True)
class DispatchBudget:
    """The counts a request is judged against: heavy (Sonnet/Opus) dispatches so far and their limit, the Opus dispatches,
    and all dispatches (the id numbering)."""

    heavy: int
    limit: int
    opus_used: int
    dispatched: int


def _request_action(a, log, name, r, types, budget: DispatchBudget):
    """The action a valid request becomes; None (after logging a reject) when the opus budget is used up."""
    agent, model, brief = r["agent"], r.get("model"), r["brief"]
    if budget.heavy >= budget.limit:
        return {
            "action": "ask_main",
            "message": f"Sonnet/Opus dispatch budget reached ({budget.heavy} of {budget.limit}); request {name} not run",
        }
    eff = model or (types or {}).get(agent, {}).get("model")
    if eff == MODEL_OPUS and budget.opus_used >= int(os.environ.get(ENV_MAX_OPUS, DEFAULT_MAX_OPUS)):
        append_event(log, {"ev": "reject", "request": name, "why": "opus budget used up"})
        return None
    if agent in gated():
        return {
            "action": "ask_main",
            "message": f"lead asks to run '{agent}' (outward-facing); approve by re-running with ORCH_GATED unset for it. brief: {brief}",
        }
    rid = f"a{budget.dispatched + 1}"  # ids are numbered from ALL dispatches (graph.py), not the heavy ones
    bp = os.path.realpath(os.path.join(a.dir, brief))
    why = f"requested by file {name}: {brief}"
    if eff == MODEL_OPUS:  # Opus only behind a logged route (routing_log.unlogged_routes): the lead's reason, or none given
        why = f"route: lead request {r.get('reason') or 'no reason given'}; {why}"
    return {
        "action": "dispatch",
        "id": rid,
        "agent": agent,
        "model": model,
        "task": None,
        "role": "other",
        "why": why,
        "prompt": f"Read {os.path.relpath(bp, a.dir)} and do what it says."
        + tail(a, rid, "|".join(ROLES[agent][0] if agent in ROLES else (DONE, FAIL, BLOCKED))),
    }


def _load_request(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except ValueError:
        return {}


def _valid_requests(a, w, rd, log, types, rejected):
    """Yield (name, path, request) of each request file that is valid and not rejected since its last edit; a bad one stays in place and its reject is logged once per edit."""
    for name in sorted(os.listdir(rd)):
        p = os.path.join(rd, name)
        if not name.endswith(".json") or not os.path.isfile(p):
            continue
        mtime = os.path.getmtime(p)
        if rejected.get(name) == mtime:  # rejected before and not edited since: no re-parse
            continue
        r = _load_request(p)
        why = _invalid_reason(a, w, r, types)
        if why:  # a bad request stays where it is (only an accepted one moves to done/); the reject is logged once per edit
            append_event(log, {"ev": "reject", "request": name, "why": why, "mtime": mtime})
            continue
        yield name, p, r


def take_request(a, w, log) -> dict | None:
    rd = os.path.join(w, "requests")
    if not os.path.isdir(rd):
        return None
    types = agent_types()
    evs = read_jsonl(log)
    n = heavy_count(
        evs, read_jsonl(os.path.join(w, METRICS_LOG))
    )  # claude Sonnet/Opus dispatches only: Haiku, scripts and other providers do not use up the lead's budget
    limit = stage_limit(os.path.join(w, TASKS_FILE), project(a.dir))
    budget = DispatchBudget(
        heavy=n,
        limit=limit,
        opus_used=sum(1 for e in evs if e["ev"] == EV_DISPATCH and e.get("model") == MODEL_OPUS),
        dispatched=sum(1 for e in evs if e["ev"] == EV_DISPATCH),
    )
    rejected = {e.get("request"): e.get("mtime") for e in evs if e["ev"] == "reject"}  # name -> mtime of the file when it was rejected
    for name, p, r in _valid_requests(a, w, rd, log, types, rejected):
        os.makedirs(os.path.join(rd, "done"), exist_ok=True)
        os.replace(p, os.path.join(rd, "done", name))
        action = _request_action(a, log, name, r, types, budget)
        if action:
            return action
    return None
