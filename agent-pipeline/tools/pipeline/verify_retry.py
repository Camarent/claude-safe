"""retry --verify: run the task's Test lines and Done gates on its existing job commit. Green records the step DONE with a report; red records nothing. Never starts a dev."""

import re
from collections.abc import Callable
from typing import Any

from .configuration import DEV, DONE, EV_REPORT, REVIEWER, VERIFY_REPORT_LABEL
from .report_preflight import MUTATION_NAMED
from .steps_dispatch import tries_ask, tries_used_up
from .steps_history import history
from .util import append_event, jprint, paths, read_jsonl, read_text, work_path, write_text

WHY_MAX = 300


def _last_mutation_line(evs: list[dict], tid: str) -> str:
    """-> the mutation line of the task's last dev report; '' when that report names none."""
    dev = [e for e in evs if e.get("task") == tid and e.get("ev") == EV_REPORT and e.get("role") == DEV and e.get("file")]
    if not dev:
        return ""
    return next((line for line in read_text(dev[-1]["file"]).splitlines() if MUTATION_NAMED.search(line)), "")


def verify_step(a: Any, log: str, checks: Callable[[Any], tuple[str, int] | None]) -> bool:
    """checks(a) -> (note, gate count) when the Test lines and gates are green, else None. -> True when green and DONE is recorded. A used-up reviewer cap refuses before any check."""
    if tries_used_up(history(read_jsonl(log), a.step), REVIEWER):
        jprint({"verified": False, "step": a.step, "log": log, "why": tries_ask(a, a.step, REVIEWER)})
        return False
    ok = checks(a)
    if not ok:
        jprint({"verified": False, "step": a.step, "log": log, "why": "Test lines or gates red: nothing recorded, no dev started"})
        return False
    note, n = ok
    evs = read_jsonl(log)
    nums = [int(m.group(1)) for x in evs if (m := re.fullmatch(r"retry-(\d+)", str(x.get("id", ""))))]
    rid = f"retry-{max(nums, default=0) + 1}"
    f = work_path(paths(a)[0], f"report-{rid}.md", create=True)
    mut = _last_mutation_line(evs, a.step)
    write_text(f, f"VERDICT: {DONE}\n{VERIFY_REPORT_LABEL}: {note}; {n} gate command(s) green.\n" + (f"{mut}\n" if mut else ""))
    append_event(
        log,
        {"ev": EV_REPORT, "id": rid, "task": a.step, "role": DEV, "verdict": DONE, "reason": "retry --verify green", "why": note[:WHY_MAX], "file": f},
    )
    jprint({"recorded": "done", "step": a.step, "log": log, "why": "Test lines and gates green on the job commit: no dev started"})
    return True
