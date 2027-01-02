"""The plain text table of the numbers of a feature (run_numbers.py), one column per feature."""

from collections.abc import Sequence
from typing import Any

from pipeline.configuration.event_causes import EVENT_LATE_KEY

from retro import exam_session_numbers, plan_numbers, refusal_numbers

SEVERITIES = ("wrong", "risky", "nit")  # the counts an audit report carries, blocking ones first
NOT_RECORDED = "-"
ROUTING_FAULT = {"code": "code (routing fault: work of a dev)"}  # label of a fixer cause that should not occur

Numbers = dict[str, Any]


def _pct(share: float | None) -> str:
    return NOT_RECORDED if share is None else f"{share:.0%}"


def _num(value: float | None) -> str:
    return NOT_RECORDED if value is None else f"{value:g}"


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _red_text(row: dict[str, int]) -> str:
    """A red check row: its red count, the part already red on a task tree, the part not checked, the rest (green on the task trees), and the runs that
    could not start."""
    text = f"{row['red']} red, {row['task_red']} already red on the task tree, {row['unchecked']} not checked"
    rest = row["red"] - row["task_red"] - row["unchecked"]
    return text + (f", {rest} green on the task tree" if rest else "") + (f"; {row['not_run']} could not start" if row["not_run"] else "")


def _not_run_cells(row: Numbers) -> dict[str, str]:
    """The checks that did not run because of an earlier pass on the same tree, with the time saved, and those that another check contains."""
    kinds = ", ".join(f"{k} {n}" for k, n in row["kept_by_kind"].items())
    unknown = f", time of {row['without_seconds']} not recorded" if row["without_seconds"] else ""
    return {
        "passed on the same tree before": f"{_count(row['kept'], 'check run')}{f' ({kinds})' if kinds else ''}, {row['seconds'] / 60:.0f} min saved{unknown}",
        "contained in another check": _count(row["contained"], "check run"),
    }


def _money(groups: dict[str, dict]) -> dict[str, str]:
    return {k: f"${g['usd']:.2f}, {_count(g['sessions'], 'session')}" for k, g in groups.items()}


def _audit_text(r: dict) -> str:
    """The findings of one audit role by severity, and its steps."""
    text = ", ".join(f"{r[k]} {k}" for k in SEVERITIES) + f" in {_count(r['steps'], 'step')}"
    return text + (f", {r['steps_without_counts']} without counts" if r["steps_without_counts"] else "")


def _session_cells(r: dict) -> dict[str, str]:
    """A row for which no session has a value is left out."""
    out = {}
    if r["sessions_with_edit"]:
        out["calls before first edit, median"] = f"{_num(r['calls_before_first_edit_median'])} ({_count(r['sessions_with_edit'], 'session')})"
    if r["calls_median"]:
        out["calls, median"] = f"{_num(r['calls_median'])} ({r['transcripts']} of {_count(r['sessions'], 'session')} with a transcript)"
    if r["sessions_with_search"]:
        out["first search was lp"] = f"{r['first_search_lp']} of {r['sessions_with_search']}"
    return out


def cells(n: Numbers) -> dict[str, dict[str, str]]:
    """-> {section: {row label: text}} of the numbers N, in print order."""
    cost, time, merges, tasks, reviews = n["cost"], n["time"], n["merges"], n["tasks"], n["reviews"]
    stops, escalations = n["stops"], n["escalations"]
    return {
        "Cost": {"total": f"${cost['total_usd']:.2f}", "lead and its agents, not in the total": f"${cost['lead_usd_not_in_total']:.2f}"},
        "Cost by role": _money(cost["by_role"]),
        "Cost by model": _money(cost["by_model"]),
        "Planning": plan_numbers.cells(n["planning"]),
        "Skipped at a usage limit": {provider: _count(k, "session") for provider, k in n["skipped_at_usage_limit"].items()},
        "Time": {
            "wall time": f"{time['wall_hours']:.1f} h",
            "steps running, average": f"{time['steps_running_average']:.2f}",
            "wall time with two or more tasks in work": _pct(time["two_tasks_share"]),
        },
        "Merges": {
            "merge steps": f"{merges['merges']}, {merges['red']} red",
            "merge time": f"{merges['minutes']} min ({merges['minutes'] / 60:.1f} h)",
            "gate commands": f"{merges['gate_minutes']} min",
            "the rest: reruns of Test lines, git": f"{merges['test_line_minutes']} min ({_pct(merges['test_line_share'])})",
        },
        "Checks not run": _not_run_cells(n["checks_not_run"]),
        "Red checks": {f"{part}: {gate}": _red_text(row) for part, rows in n["red_checks"].items() for gate, row in sorted(rows.items())} or {"none": "0 red"},
        "Tasks": {
            "planned -> final": f"{_num(tasks['planned'])} -> {tasks['final']}",
            "fix tasks per planned task": _num(tasks["fix_tasks_per_planned"]),
            "longest chain of the plan": f"{_num(tasks['longest_chain'])} of {_num(tasks['planned'])} tasks",
        },
        "Reviews": {
            "failed": f"{reviews['failed']} of {reviews['all']} ({_pct(reviews['failed_share'])})",
            "escalated": str(reviews["escalated"]),
            "late findings": str(reviews[EVENT_LATE_KEY]),
            **{f"round {k}, failed": f"{r['failed']} of {r['all']}, {_count(r[EVENT_LATE_KEY], 'late finding')}" for k, r in reviews["by_round"].items()},
        },
        "Plan review": {"criteria changed by fix rounds": "no fix round recorded" if n["criteria_changed"] is None else str(n["criteria_changed"])},
        "Stops": {"all": str(stops["all"]), **{k: str(v) for k, v in stops["by_cause"].items()}},
        "Fixer sessions by cause": {ROUTING_FAULT.get(k, k): text for k, text in _money(n["fixer_by_cause"]).items()} or {"none": "0 sessions"},
        "Escalations": {"all": f"${escalations['usd']:.2f}, {_count(escalations['all'], 'session')}", **_money(escalations["by_role"])},
        "Audit findings, all rounds": {role: _audit_text(r) for role, r in n["audits"]["by_role"].items()},
        "Examiner sessions": {"all looks": exam_session_numbers.line(n["examiners"])} if n["examiners"] else {},
        "Examiner findings by cause": {cause: str(count) for cause, count in n["examiner_findings"].items()},
        "Sessions": {f"{role}: {label}": text for role, r in n["sessions"].items() for label, text in _session_cells(r).items()},
        "Refused, failed and cut calls": refusal_numbers.cells(n["calls_without_result"]),
    }


def render(features: Sequence[Numbers]) -> str:
    """-> the plain text table: one column per feature; a row one of them lacks shows `-`."""
    columns = [cells(n) for n in features]
    table: list[tuple[str, str, list[str]]] = [("", "", [n["feature"] for n in features])]
    for section in columns[0]:
        labels = dict.fromkeys(label for c in columns for label in c[section])
        table += [(section, label, [c[section].get(label, NOT_RECORDED) for c in columns]) for label in labels]
    wide = max(len(label) for _, label, _ in table)
    widths = [max(len(row[i]) for _, _, row in table) for i in range(len(columns))]
    lines: list[str] = []
    current = ""
    for section, label, row in table:
        if section != current:
            lines += ["", section]
            current = section
        lines.append(("  " + "  ".join([label.ljust(wide), *(text.ljust(w) for text, w in zip(row, widths, strict=True))])).rstrip())
    return "\n".join(lines)
