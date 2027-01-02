"""The numbers of the planning of a feature: its share of the cost, its sessions by model, the plan commands that failed, and what the planners read."""

import collections
import json
import re
from collections.abc import Callable, Iterable, Iterator

from pipeline.configuration.paths import TOOLS_DIR
from pipeline.configuration.verdicts import ARCHITECT
from pipeline.pr_body import NOT_RECORDED
from pipeline.session_totals import tool_results

PLANNING_ID = "plan"  # the session ids of planning start with it: plan, plan-opus, plan-fix, plan-phase, plan-review
# a command that runs the plan tool, not one that reads its source
PLAN_TOOL_RE = re.compile(r"(?:^|[\s;&|])(?:cs-plan|python3\s+(?:-\w+\s+)*\S*/plan\.py)\s+[a-z]")
TOOLS_MARK = "/".join(TOOLS_DIR.split("/")[-2:]) + "/"  # the folder of the installed pipeline, also under `~`


def is_planning(row: dict) -> bool:
    """-> True for the metrics row of a session that plans or reviews the plan; a fix plan of a running stage is none."""
    return str(row.get("id") or "").startswith(PLANNING_ID)


def _reads(path: str) -> Iterator[tuple[str, int]]:
    """-> ("plan tool", 1 when it failed) or ("source" or "other", characters) per tool call of the transcript PATH."""
    for _, call, text, failed in tool_results(path):
        if PLAN_TOOL_RE.search(str(call.get("command") or "")):
            yield "plan tool", int(failed)
        else:
            yield ("source" if TOOLS_MARK in json.dumps(call) else "other"), len(text)


def _by_model(rows, model) -> dict[str, dict]:
    """-> {model: {usd, sessions}} of ROWS."""
    out: dict[str, dict] = {}
    for r in rows:
        one = out.setdefault(model(r), {"usd": 0.0, "sessions": 0})
        one["usd"] = round(one["usd"] + float(r.get("cost_usd") or 0), 2)
        one["sessions"] += 1
    return out


def _call_numbers(paths) -> dict[str, int | None]:
    """-> the plan commands run and failed, and the characters read, in the transcripts PATHS; all None without one."""
    sums, calls = collections.Counter[str](), 0
    for path in paths:
        for kind, n in _reads(path):
            sums[kind] += n
            calls += kind == "plan tool"
    found = {
        "plan_tool_calls": calls,
        "plan_tool_failed": sums["plan tool"],
        "chars_read": sums["source"] + sums["other"],
        "chars_pipeline_source": sums["source"],
    }
    return {key: n if paths else None for key, n in found.items()}


def numbers(rows: Iterable[dict], total_usd: float, model: Callable[[dict], str], find: Callable[[str], str | None]) -> dict:
    """-> the planning numbers of the session ROWS of a feature that cost TOTAL_USD; {} when it planned nothing. MODEL names the model of a row, FIND gives
    the transcript of a session id. What the calls did is None without a transcript."""
    mine = [r for r in rows if is_planning(r)]
    if not mine:
        return {}
    usd = sum(float(r.get("cost_usd") or 0) for r in mine)
    planners = dict.fromkeys(str(r.get("sid") or f"no id of row {n}") for n, r in enumerate(mine) if r.get("agent") == ARCHITECT)
    paths = [path for sid in planners if (path := find(sid))]
    share = round(usd / total_usd, 3) if total_usd else None
    found = {"planner_sessions": len(planners), "planner_transcripts": len(paths)}
    return {"usd": round(usd, 2), "share": share, "by_model": _by_model(mine, model)} | found | _call_numbers(paths)


def cells(n: dict) -> dict[str, str]:
    """-> {row label: text} of the numbers N; {} for a feature without planning sessions."""
    if not n:
        return {}
    share = "" if n["share"] is None else f" ({n['share']:.0%} of the total)"
    rows = {"cost": f"${n['usd']:.2f}{share}"}
    rows |= {f"on {model}": f"${r['usd']:.2f}, {r['sessions']} session{'' if r['sessions'] == 1 else 's'}" for model, r in n["by_model"].items()}
    seen, planned = n["planner_transcripts"], n["planner_sessions"]
    part = f" (partial: {seen} of {planned} transcripts)" if seen < planned else ""
    if planned:
        rows["failed plan commands"] = f"{n['plan_tool_failed']} of {n['plan_tool_calls']}{part}" if seen else NOT_RECORDED
        rows["characters the planner read"] = f"{n['chars_read']}, {n['chars_pipeline_source']} of them pipeline source{part}" if seen else NOT_RECORDED
    return rows
