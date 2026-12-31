"""Log views of orch.py: triggers, retro incidents, the dispatch chain. Imported by cli_orch."""

import os
import sys

from .configuration import EV_DISPATCH, EV_REPORT, RETRO_RULE, WORK_DIR
from .triggers import trigger_log
from .util import TOOLS, read_jsonl


def cmd_triggers(a) -> None:
    """One line per trigger: when, stage, step, agent model/effort, outcome, important?, why."""
    recs = read_jsonl(trigger_log(a))
    out = {(r["stage"], r["id"]): r["verdict"] for r in recs if r["ev"] == "outcome"}
    for r in recs:
        if r["ev"] != "trigger" or (a.stage and r["stage"] != a.stage):
            continue
        v = out.get((r["stage"], r["id"]), "pending")
        imp = "yes" if v in ("FIXES", "MISSING", "BLOCKED", "FAIL") else "no" if v != "pending" else "?"
        print(
            f"{r['ts']} {r['stage']} {r['id']} {r['step'] or 'request'} {r['agent']} {r.get('model') or 'default'}/{r.get('effort') or 'default'} -> {v} important={imp} | {r['why']}"
        )


def retro_task(stage: str) -> str:
    """-> the last line of `orch.py retro`: the file the lead writes for STAGE and what the retro does."""
    return f"Write {WORK_DIR}/{stage}/retro/retro.md {RETRO_RULE}"


def incident_lines(a):
    """Retro: suspected reviewer misses (red final-test, merge-fix, blocked pr-ready) matched to the task patches `wt.py merge` saved. Never fails the retro."""
    try:
        if TOOLS not in sys.path:
            sys.path.insert(0, TOOLS)
        from retro import incidents

        return "\n".join(incidents.render(incidents.scan(os.path.abspath(getattr(a, "dir", ".")), a.stage), a.stage))
    except Exception as e:  # noqa: BLE001  # KEEP: the retro never fails on a scan error; the failure is reported in the returned line
        return f"INCIDENTS: scan failed ({e})"


def why_from(evs, d) -> str:
    """One-line reason a step runs now: the last event of the same task that led here."""
    prev = [e for e in evs if e.get("task") == d["task"] and e["ev"] in ("report", "retry", "skip")]
    if not prev:
        return "first run of this step"
    e = prev[-1]
    if e["ev"] == EV_REPORT:
        return f"after {e.get('role')} {e.get('verdict')}" + (f" ({e['reason']})" if e.get("reason") else "")
    return f"{e['ev']} by lead" + (f": {e['note'][:80]}" if e.get("note") else "")


def chain_text(evs) -> str:
    """Log of every agent call in order: number, id, agent/model, task, reason, verdict."""
    out: list = []
    verdicts = {e["id"]: e.get("verdict") for e in evs if e["ev"] == EV_REPORT}
    for e in (x for x in evs if x["ev"] == EV_DISPATCH):
        out.append(
            f"{len(out) + 1}. {e['id']} {e['agent']}/{e.get('model') or 'default'} {e.get('task')}: {e.get('why') or '-'} -> {verdicts.get(e['id'], 'no report')}"
        )
    return "\n".join(out) + "\n"
