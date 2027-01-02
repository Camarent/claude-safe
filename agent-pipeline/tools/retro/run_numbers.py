#!/usr/bin/env python3
"""The numbers of a feature, finished or running, from its run records.

    cs-numbers FEATURE [FEATURE2] [--json]
    cs-numbers --triage [WORK]         deep and light entries against what their examiners found, over all stages of the folder WORK (.work)

FEATURE: a folder that holds orch.jsonl and metrics.jsonl (or a `phases` folder of such folders), or its name under `.work` of the current folder.
Two features print side by side. Read-only. What each number counts: "Run numbers" in practices/orch-pipeline.md."""

import argparse
import collections
import json
import os
import statistics
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir
from pipeline import lp_share
from pipeline.configuration import (
    ARCHITECT,
    AUDIT_ESCALATE_SUFFIX,
    CANNOT_RUN_RCS,
    CAUSE_E1A,
    CAUSE_E1B,
    CAUSE_E1C,
    CAUSE_E1D,
    CLAUDE_PROVIDER,
    DEV,
    ESCALATE,
    EV_DISPATCH,
    EV_FIXER_RUN,
    EV_GATE_CMD,
    EV_REPORT,
    EV_RETRO_RUN,
    EV_SESSION,
    EV_SKIP,
    FAIL,
    FIX_CODE,
    FIX_PIPELINE,
    FIX_REPORT_NAME,
    FIXES_DIR,
    GATE_KIND_FULL,
    GATE_KIND_MERGE,
    GATE_KIND_TASK,
    LEAD_AGENT_EV,
    LEAD_EV,
    METRICS_LOG,
    NOT_RUN_CONTAINED,
    NOT_RUN_KEPT,
    ORCH_LOG,
    PHASES_DIR,
    REPORT_INPUT_SUFFIX,
    REVIEWER,
    SCRIPT,
    SESS_PROVIDER_SKIPPED,
    TASKS_FILE,
    WORK_DIR,
)
from pipeline.configuration.entry_flow import CRITERIA_CHANGED_FILE
from pipeline.configuration.event_causes import EVENT_KNOWN_KEY, EVENT_LATE_KEY, KIND_AUDIT, KIND_FIX_PLAN, KIND_MERGE
from pipeline.event_cause import cause
from pipeline.fixer_report import parse_header
from pipeline.metrics import busy_of, step_spans
from pipeline.plan_files import depth_of
from pipeline.session_totals import tool_uses
from pipeline.steps_fields import step_kind
from pipeline.tasks import parse_tasks
from pipeline.util import read_jsonl, read_text
from review_guard_rules import is_fix_report, is_report

from retro import exam_finding_numbers, exam_session_numbers, exam_triage_numbers, ledger, plan_numbers, refusal_numbers
from retro.run_numbers_table import SEVERITIES, Numbers, render
from retro.stop_causes import stop_causes

E1_CAUSES = (CAUSE_E1A, CAUSE_E1B, CAUSE_E1C, CAUSE_E1D)
EDIT_TOOLS = {"Edit": "file_path", "Write": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}  # tool -> the input that names its file
FIXER = "fixer"
FIXER_CAUSES = (FIX_CODE, FIX_PIPELINE)  # the causes "Fixer sessions" names, the first one that a session's reports hold; any other is "other"
FIXER_NO_REPORT = "no report"
LOOP_ROLES = {EV_FIXER_RUN: FIXER, EV_RETRO_RUN: "retro"}  # metrics event of a session beside the driver -> the role it is counted as
RED_CHECK_PARTS = {GATE_KIND_MERGE: "merge", GATE_KIND_FULL: "final"}  # gate kind -> the part of "Red checks" it counts in


@dataclass(frozen=True, slots=True)
class Stage:
    """The records of one stage folder; a feature has one, or one per phase."""

    events: list[dict]
    metrics: list[dict]
    tasks: list[dict]  # the tasks of TASKS.md, manual steps left out
    folder: str = ""  # where its fix reports are
    criteria_changed: int | None = None  # Done criteria of backlog entries that the fix rounds of the plan review changed; None without such a round

    @property
    def sessions(self) -> list[dict]:
        """The model sessions; a script step has a session row too, without a model."""
        return [r for r in self.metrics if r.get("ev") == EV_SESSION and r.get("agent") != SCRIPT]

    def of(self, ev: str) -> list[dict]:
        """The events EV of orch.jsonl."""
        return [e for e in self.events if e.get("ev") == ev]


def _usd(rows: Iterable[dict]) -> float:
    return sum(float(r.get("cost_usd") or 0) for r in rows)


def _share(part: float, whole: float) -> float | None:
    return round(part / whole, 3) if whole else None


def _criteria_changed(d: str) -> int | None:
    """-> how many criteria the record of plan folder D names (pipeline/plan_criteria.py); None when no fix round wrote one."""
    text = read_text(os.path.join(d, CRITERIA_CHANGED_FILE))
    return len(json.loads(text)["changed"]) if text else None


def load(folder: str) -> list[Stage]:
    """-> the stages of the feature FOLDER that hold records: the folder itself, then its phases in order."""
    root = os.path.join(folder, PHASES_DIR)
    phases = [os.path.join(root, d) for d in sorted(os.listdir(root))] if os.path.isdir(root) else []
    stages = []
    for d in (folder, *phases):
        events, metrics = (read_jsonl(os.path.join(d, name), quiet=True, errors="replace") for name in (ORCH_LOG, METRICS_LOG))
        if events or metrics:
            tasks = [t for t in parse_tasks(os.path.join(d, TASKS_FILE)) if not t.get("manual")]
            stages.append(Stage(events, metrics, tasks, d, _criteria_changed(d)))
    return stages


def _grouped(rows: Iterable[dict], key: Callable[[dict], str]) -> dict[str, dict]:
    """-> {key: {usd, sessions}}, the costliest first."""
    groups = collections.defaultdict(list)
    for r in rows:
        groups[key(r)].append(r)
    sums = {k: {"usd": round(_usd(rs), 2), "sessions": len(rs)} for k, rs in groups.items()}
    return dict(sorted(sums.items(), key=lambda kv: (-kv[1]["usd"], kv[0])))


def _model(r: dict) -> str:
    """A session on another provider keeps the model name it was routed as: the provider tells them apart."""
    if role := LOOP_ROLES.get(str(r.get("ev"))):
        return f"{role}, model not recorded"
    provider = r.get("provider") or CLAUDE_PROVIDER
    return str(r.get("model") or "?") + ("" if provider == CLAUDE_PROVIDER else f" on {provider}")


def _cost(stages: Sequence[Stage]) -> Numbers:
    beside = [r for s in stages for r in s.metrics if r.get("ev") in LOOP_ROLES]
    paid = [r for s in stages for r in s.sessions] + beside
    return {
        "total_usd": round(_usd(paid), 2),
        "by_role": _grouped(paid, lambda r: LOOP_ROLES.get(str(r.get("ev"))) or str(r.get("agent") or "?")),
        "by_model": _grouped(paid, _model),
        "lead_usd_not_in_total": round(_usd(r for s in stages for r in s.metrics if r.get("ev") in (LEAD_EV, LEAD_AGENT_EV)), 2),
    }


def _skipped(stages: Sequence[Stage]) -> dict[str, int]:
    """-> {provider: sessions that were routed to it and went to claude at once, because its usage limit was reached}."""
    return dict(collections.Counter(str(r[SESS_PROVIDER_SKIPPED]) for s in stages for r in s.sessions if r.get(SESS_PROVIDER_SKIPPED)))


def _task_spans(stages: Sequence[Stage]) -> list[tuple[tuple[int, str], float, float]]:
    """-> ((stage, task), start, end) of every step of a planned or fix task; merges, audits and other steps of the stage are left out."""
    return [
        ((n, step["task"]), start, end)
        for n, s in enumerate(stages)
        for ids in [{e["id"] for e in s.tasks}]
        for step, start, end in step_spans(s.events)
        if step.get("task") in ids
    ]


def _seconds_shared(spans: Iterable[tuple[tuple[int, str], float, float]]) -> float:
    """-> the seconds in which steps of two or more tasks ran."""
    marks = sorted((t, delta, task) for task, start, end in spans for t, delta in ((start, 1), (end, -1)))
    running: collections.Counter[tuple[int, str]] = collections.Counter()
    shared, before = 0.0, 0.0
    for t, delta, task in marks:
        if sum(1 for n in running.values() if n > 0) > 1:
            shared += t - before
        running[task] += delta
        before = t
    return shared


def _time(stages: Sequence[Stage]) -> Numbers:
    wall, busy = busy_of([span for s in stages for span in step_spans(s.events)])
    return {
        "wall_hours": round(wall / 3600, 2),
        "steps_running_average": round(busy, 2),
        "two_tasks_share": _share(_seconds_shared(_task_spans(stages)), wall),
    }


def _merges(stages: Sequence[Stage]) -> Numbers:
    """A merge runs the gate commands on the merged tree, then the Test lines of merged tasks. Only the gate commands have their own records:
    the rest of a merge step is those Test lines plus the git work."""
    merges = [(end - start) / 60 for s in stages for step, start, end in step_spans(s.events) if step_kind(step) == KIND_MERGE]
    red = sum(1 for s in stages for e in s.of(EV_REPORT) if e.get("verdict") == FAIL and step_kind(e) == KIND_MERGE)
    gates = sum(float(r.get("seconds") or 0) for s in stages for r in s.metrics if r.get("ev") == EV_GATE_CMD and r.get("kind") == GATE_KIND_MERGE) / 60
    minutes = sum(merges)
    rest = max(0.0, minutes - gates)
    return {
        "merges": len(merges),
        "red": red,
        "minutes": round(minutes),
        "gate_minutes": round(gates),
        "test_line_minutes": round(rest),
        "test_line_share": _share(rest, minutes),
    }


def _task_gate_reds(stages: Sequence[Stage]) -> dict[str, bool]:
    """-> {gate name: whether the last task gate run of a task had it red} of the gates the task gates ran."""
    last = {
        (str(r.get("gate")), n, r.get("task")): r["rc"]
        for n, s in enumerate(stages)
        for r in s.metrics
        if r.get("ev") == EV_GATE_CMD and r.get("kind") == GATE_KIND_TASK and r.get("rc") not in (None, *CANNOT_RUN_RCS)
    }
    return {gate: any(rc for (name, _n, _task), rc in last.items() if name == gate) for gate, _n, _task in last}


def _red_checks(stages: Sequence[Stage]) -> dict[str, dict[str, dict[str, int]]]:
    """-> {part: {gate name: {"red", "task_red", "unchecked", "not_run"}}} of the merge and final gate commands that did not pass: part `merge` or `final`
    (GATE_KIND_FULL). `task_red`: red on a task tree too, by the task_red key of a merge record; for a final gate, which has none, by the task gate runs of
    the same gate. `unchecked`: neither says. The rest of `red` was green on the task trees. `not_run`: the command could not start, which is no red. A
    skipped command does not count."""
    out: dict[str, dict[str, dict[str, int]]] = {part: {} for part in RED_CHECK_PARTS.values()}
    on_tasks = _task_gate_reds(stages)
    for r in (r for s in stages for r in s.metrics if r.get("ev") == EV_GATE_CMD and r.get("rc") and not r.get("skipped")):
        part, gate = RED_CHECK_PARTS.get(str(r.get("kind"))), str(r.get("gate"))
        if part is None:
            continue
        row = out[part].setdefault(gate, {"red": 0, "task_red": 0, "unchecked": 0, "not_run": 0})
        if r["rc"] in CANNOT_RUN_RCS:
            row["not_run"] += 1
            continue
        task_red = r.get("task_red", on_tasks.get(gate) if r["kind"] == GATE_KIND_FULL else None)
        row["red"] += 1
        row["unchecked"] += task_red is None
        row["task_red"] += task_red is True
    return out


def _not_run(stages: Sequence[Stage]) -> Numbers:
    """The gate commands that did not run: `kept` ones had passed on the same tree, and `seconds` is what those passes took (`without_seconds`: of so many
    it is not known); `contained` ones are part of another check of the same run. A record of an older version gives no reason: it is a kept one."""
    rows = [r for s in stages for r in s.metrics if r.get("ev") == EV_GATE_CMD and r.get("skipped")]
    kept = [r for r in rows if r.get("why", NOT_RUN_KEPT) == NOT_RUN_KEPT]
    times = [float(r["kept_seconds"]) for r in kept if isinstance(r.get("kept_seconds"), int | float)]
    by_kind = collections.Counter(str(r.get("kind")) for r in kept)
    return {
        "kept": len(kept),
        "seconds": round(sum(times)),
        "without_seconds": len(kept) - len(times),
        "kept_by_kind": dict(sorted(by_kind.items())),
        "contained": sum(r.get("why") == NOT_RUN_CONTAINED for r in rows),
    }


def _planned(s: Stage) -> list[dict] | None:
    """-> the tasks of the first plan: the task files the first fix plan found; without a fix plan, every task. None when a fix plan of an older version
    did not record them."""
    rounds = [e for e in s.of(EV_DISPATCH) if step_kind(e) == KIND_FIX_PLAN]
    if not rounds:
        return s.tasks
    known = rounds[0].get(EVENT_KNOWN_KEY)
    return [e for e in s.tasks if e["id"] in known] if isinstance(known, list) else None


def _final(s: Stage) -> list[dict]:
    """-> the tasks a developer worked on or still has to: a task skipped before any developer is no work."""
    worked = {e.get("task") for e in s.of(EV_DISPATCH) if e.get("role") == DEV}
    skipped = {e.get("task") for e in s.of(EV_SKIP)}
    return [e for e in s.tasks if e["id"] in worked or e["id"] not in skipped]


def _tasks(stages: Sequence[Stage]) -> Numbers:
    plans = [_planned(s) for s in stages]
    known = [p for p in plans if p is not None]
    complete = len(known) == len(plans)
    planned = sum(map(len, known)) if complete else None
    final = sum(len(_final(s)) for s in stages)
    return {
        "planned": planned,
        "final": final,
        "fix_tasks_per_planned": round((final - planned) / planned, 2) if planned else None,
        "longest_chain": max((max(depth_of(p).values(), default=0) for p in known), default=0) if complete else None,
    }


def _reviews(stages: Sequence[Stage]) -> Numbers:
    """A round is the n-th review of its task; its late findings are the new ones in code that did not change since the review before."""
    rounds: dict[int, dict[str, int]] = {}
    for s in stages:
        seen: collections.Counter[str] = collections.Counter()
        for e in s.of(EV_REPORT):
            if e.get("role") != REVIEWER:
                continue
            seen[str(e.get("task"))] += 1
            row = rounds.setdefault(seen[str(e.get("task"))], {"all": 0, "failed": 0, "escalated": 0, EVENT_LATE_KEY: 0})
            row["all"] += 1
            row["failed"] += e.get("verdict") == FAIL
            row["escalated"] += e.get("verdict") == ESCALATE
            row[EVENT_LATE_KEY] += int(e.get(EVENT_LATE_KEY) or 0)
    total = {k: sum(r[k] for r in rounds.values()) for k in ("all", "failed", "escalated", EVENT_LATE_KEY)}
    return {**total, "failed_share": _share(total["failed"], total["all"]), "by_round": {str(n): rounds[n] for n in sorted(rounds)}}


def _stops(stages: Sequence[Stage]) -> Numbers:
    causes = sum((stop_causes(s.events) for s in stages), collections.Counter())
    return {"all": causes.total(), "by_cause": dict(causes.most_common())}


def _fixer_cause(s: Stage, run: dict) -> str:
    """-> the cause that the fix reports of the fixer session RUN name."""
    headers = [parse_header(read_text(os.path.join(s.folder, FIXES_DIR, FIX_REPORT_NAME.format(ask_id=ask)))) for ask in run.get("ask_ids") or []]
    causes = {h.cause for h in headers if h}
    return next((c for c in FIXER_CAUSES if c in causes), "other" if causes else FIXER_NO_REPORT)


def _fixer(stages: Sequence[Stage]) -> dict[str, dict]:
    """-> {cause: {usd, sessions}}. A fixer is for faults of the pipeline: a session with cause `code` did the work of a dev, a routing fault."""
    runs = [(s, r) for s in stages for r in s.metrics if r.get("ev") == EV_FIXER_RUN]
    groups: dict[str, list[dict]] = {}
    for s, r in runs:
        groups.setdefault(_fixer_cause(s, r), []).append(r)
    return {c: {"usd": round(_usd(rs), 2), "sessions": len(rs)} for c, rs in sorted(groups.items(), key=lambda kv: -_usd(kv[1]))}


def _escalated_sessions(s: Stage) -> list[dict]:
    """-> the sessions that ran on a stronger model because a cheaper one gave up or failed: an E1 dispatch, the rerun of an audit, and the planner that
    follows a planner with the verdict ESCALATE."""
    steps = {e["id"] for e in s.of(EV_DISPATCH) if cause(e) in E1_CAUSES or str(e.get("task") or "").endswith(AUDIT_ESCALATE_SUFFIX)}
    dispatched = {e.get("id") for e in s.of(EV_DISPATCH)}
    plans = [r for r in s.sessions if r.get("agent") == ARCHITECT and r.get("id") not in dispatched]
    after = [r for before, r in zip(plans, plans[1:], strict=False) if before.get("verdict") == ESCALATE]
    return [r for r in s.sessions if r.get("id") in steps] + after


def _escalations(stages: Sequence[Stage]) -> Numbers:
    rows = [r for s in stages for r in _escalated_sessions(s)]
    return {"all": len(rows), "usd": round(_usd(rows), 2), "by_role": _grouped(rows, lambda r: str(r.get("agent") or "?"))}


def _audit_steps(s: Stage) -> list[dict]:
    """-> one row per audit session's step: its last verdict and its last counted findings (None when no report of it counted them). The script step that
    takes over the report of an entry ran no audit: `examiners` counts the sessions behind it."""
    audits = {e.get("id") for e in s.of(EV_DISPATCH) if step_kind(e) == KIND_AUDIT and SCRIPT not in (e.get("role"), e.get("agent"))}
    steps: dict[str, dict] = {}
    for e in s.of(EV_REPORT):
        if e.get("id") not in audits:
            continue
        row = steps.setdefault(e["task"], {"step": e["task"], "role": e.get("role") or "?", "verdict": "", "findings": None})
        row["verdict"] = e.get("verdict")
        counts = (e.get("marks") or {}).get("counts")
        if counts:
            row["findings"] = {k: counts.get(k, 0) for k in SEVERITIES}
    return list(steps.values())


def _audits(stages: Sequence[Stage]) -> Numbers:
    """A finding that stays open counts again in the next round."""
    steps = [row for s in stages for row in _audit_steps(s)]
    by_role = {}
    for role in sorted({r["role"] for r in steps}):
        mine = [r["findings"] for r in steps if r["role"] == role]
        counted = [f for f in mine if f]
        by_role[role] = {"steps": len(mine), "steps_without_counts": len(mine) - len(counted), **{k: sum(f[k] for f in counted) for k in SEVERITIES}}
    return {"steps": steps, "by_role": by_role}


def _edits_project(name: str, call: dict) -> bool:
    """An agent's own report and the input file of its report are no work on the project."""
    path = os.path.abspath(str(call.get(EDIT_TOOLS.get(name, "")) or ""))
    return name in EDIT_TOOLS and not (path.endswith(REPORT_INPUT_SUFFIX) or is_report(path) or is_fix_report(path))


def _transcript(path: str) -> tuple[int, int | None, bool | None]:
    """-> (calls, calls before the first edit of a project file, whether the first code search was `lp`); None for what the session never did."""
    calls, before_edit, first_lp = 0, None, None
    for name, call in tool_uses(path):
        if before_edit is None and _edits_project(name, call):
            before_edit = calls
        if first_lp is None and (found := lp_share.classify(name, call)):
            first_lp = found.startswith("local:")
        calls += 1
    return calls, before_edit, first_lp


def _sessions(stages: Sequence[Stage], find: Callable[[str], str | None]) -> Numbers:
    """A resumed session has several rows and one transcript, which counts once."""
    by_role = collections.defaultdict(list)
    for s in stages:
        for r in s.sessions:
            by_role[str(r.get("agent") or "?")].append(str(r.get("sid") or ""))
    out = {}
    for role, sids in sorted(by_role.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        read = [_transcript(path) for sid in dict.fromkeys(filter(None, sids)) if (path := find(sid))]
        edits = [before for _, before, _ in read if before is not None]
        searches = [lp for _, _, lp in read if lp is not None]
        out[role] = {
            "sessions": len(sids),
            "transcripts": len(read),
            "calls_median": statistics.median(calls for calls, _, _ in read) if read else None,
            "calls_before_first_edit_median": statistics.median(edits) if edits else None,
            "sessions_with_edit": len(edits),
            "first_search_lp": sum(searches),
            "sessions_with_search": len(searches),
        }
    return out


def numbers(name: str, stages: Sequence[Stage], find: Callable[[str], str | None] = ledger.find_transcript) -> Numbers:
    """-> all numbers of the feature NAME. FIND gives the transcript file of a session id."""
    criteria = [s.criteria_changed for s in stages if s.criteria_changed is not None]
    return {
        "feature": name,
        "cost": _cost(stages),
        "planning": plan_numbers.numbers((r for s in stages for r in s.sessions), _cost(stages)["total_usd"], _model, find),
        "skipped_at_usage_limit": _skipped(stages),
        "time": _time(stages),
        "merges": _merges(stages),
        "checks_not_run": _not_run(stages),
        "red_checks": _red_checks(stages),
        "tasks": _tasks(stages),
        "reviews": _reviews(stages),
        "criteria_changed": sum(criteria) if criteria else None,
        "stops": _stops(stages),
        "fixer_by_cause": _fixer(stages),
        "escalations": _escalations(stages),
        "audits": _audits(stages),
        "examiners": exam_session_numbers.numbers(r for s in stages for r in s.sessions),
        "examiner_findings": exam_finding_numbers.numbers(e for s in stages for e in s.events),
        "sessions": _sessions(stages, find),
        "calls_without_result": refusal_numbers.numbers(stages, find),
    }


def _folder(feature: str) -> str:
    return feature if os.path.isdir(feature) else os.path.join(WORK_DIR, feature)


def main(argv: Sequence[str] | None = None, find: Callable[[str], str | None] = ledger.find_transcript) -> int:
    ap = argparse.ArgumentParser(prog="cs-numbers", description="The numbers of a feature from its run records; two features print side by side.")
    ap.add_argument("feature", nargs="?", help="the feature's folder, or its name under .work")
    ap.add_argument("other", nargs="?", help="a second feature to compare with")
    ap.add_argument("--json", action="store_true", help="print a JSON list with one object per feature")
    ap.add_argument(
        "--triage", action="store_true", help="the class of each examined backlog entry against its result, over all stages below FEATURE (default .work)"
    )
    a = ap.parse_args(argv)
    if a.triage:
        print(exam_triage_numbers.render(exam_triage_numbers.examined(a.feature or WORK_DIR)))
        return 0
    if not a.feature:
        ap.error("name a feature")
    found = []
    for feature in filter(None, (a.feature, a.other)):
        folder = _folder(feature)
        stages = load(folder)
        if not stages:
            print(f"cs-numbers: no run records in {folder}", file=sys.stderr)
            return 2
        found.append(numbers(os.path.basename(os.path.abspath(folder)), stages, find))
    print(json.dumps(found, indent=2) if a.json else render(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())
