"""The generated body of a stage PR: goal, task outcomes, gate and audit verdicts, cost and follow-ups.

Read from the stage folder (TASKS.md, orch.jsonl, metrics.jsonl, the browser-check reports). A missing record reads `not recorded`;
no machine path is written (no absolute path of the checkout or the worktree).
"""

import os

from . import webskip
from .configuration.layout import METRICS_LOG, ORCH_LOG, TASKS_FILE, WORK_DIR
from .configuration.limits import EV_GATE_CMD, EV_REPORT, EV_SESSION, EV_SKIP
from .configuration.verdicts import AUDITORS
from .stagedir import stage_root
from .util import read_jsonl, read_text

NOT_RECORDED = "not recorded"


def _goal_and_tasks(w):
    """-> (goal, [(task id, title)]) from the stage TASKS.md; ('', []) when the file is missing."""
    goal, tasks = "", []
    for line in read_text(os.path.join(w, TASKS_FILE)).splitlines():
        s = line.strip()
        if s.startswith("Goal:") and not goal:
            goal = s[len("Goal:") :].strip()
        elif s.startswith("- task-"):
            tid, _, title = s[2:].partition(" ")
            tasks.append((tid, title.partition(" - ")[0].strip()))
    return goal, tasks


def _outcomes(rows):
    """-> {task id: verdict} of the last report of each task (the auditors' reports excluded)."""
    return {e.get("task"): e.get("verdict") for e in rows if e.get("ev") == EV_REPORT and e.get("role") not in AUDITORS}


def _audits(rows):
    """-> one line per auditor report: role, task and verdict."""
    return [f"- {e.get('role')} on {e.get('task')}: {e.get('verdict')}" for e in rows if e.get("ev") == EV_REPORT and e.get("role") in AUDITORS]


def _gates(rows):
    """-> one line per gate of the stage (metrics.jsonl gate_cmd records): the last run's verdict, with the run and red counts when it ran more than once."""
    runs: dict[str, list] = {}
    for e in rows:
        if e.get("ev") == EV_GATE_CMD:
            runs.setdefault(e.get("gate"), []).append(e.get("rc"))
    out = []
    for gate, rcs in runs.items():
        verdict = "green" if rcs[-1] == 0 else f"red (rc {rcs[-1]})"
        extra = f" ({len(rcs)} runs, {sum(1 for rc in rcs if rc != 0)} red)" if len(rcs) > 1 else ""
        out.append(f"- `{gate}`: {verdict}{extra}")
    return out


def _cost(rows):
    """-> the summed session cost line, or '' when no session is recorded."""
    sessions = [e for e in rows if e.get("ev") == EV_SESSION]
    if not sessions:
        return ""
    total = sum(float(e.get("cost_usd") or 0) for e in sessions)
    return f"{total:.4f} USD over {len(sessions)} session(s)"


def _follow_ups(root, stage, rows):
    """-> the UNVERIFIED-WEB lines, the timed-out skips with their notes, one line each."""
    lines = webskip.skips(root, stage)
    lines += [f"SKIPPED {e.get('task')}: {e['note']}" for e in rows if e.get("ev") == EV_SKIP and e.get("timed_out") and e.get("note")]
    return lines


def _section(title, lines):
    return f"## {title}\n" + ("\n".join(lines) if lines else NOT_RECORDED)


def build(a_dir, stage) -> str:
    """-> the markdown body of the PR of STAGE under A_DIR; every section says `not recorded` when its record is missing."""
    root = stage_root(a_dir, stage) or a_dir
    w = os.path.join(root, WORK_DIR, stage)
    orch = read_jsonl(os.path.join(w, ORCH_LOG))
    metrics = read_jsonl(os.path.join(w, METRICS_LOG))
    goal, tasks = _goal_and_tasks(w)
    outcomes = _outcomes(orch)
    cost = _cost(metrics)
    return "\n\n".join(
        [
            f"Stage `{stage}`. Task list: `{WORK_DIR}/{stage}/{TASKS_FILE}`. Opened by the pipeline as a draft; marked ready after the last audit.",
            _section("Goal", [goal] if goal else []),
            _section("Task outcomes", [f"- {tid} {title}: {outcomes.get(tid, NOT_RECORDED)}" for tid, title in tasks]),
            _section("Gates", _gates(metrics)),
            _section("Audits", _audits(orch)),
            _section("Cost", [cost] if cost else []),
            _section("Follow-ups", _follow_ups(root, stage, orch)),
        ]
    )
