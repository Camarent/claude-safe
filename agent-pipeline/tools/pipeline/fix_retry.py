"""The start check of a fix plan, run when its report is in: a plan that fails goes back to the planner with what is wrong and the whole text of each finding
it left out. A bounded number of runs on the routed model, then one on Opus (audit_fix_plan.fix_step), then the lead (plan_start_gate.plan_check_ask)."""

import glob
import os
import re

from .configuration import ARCHITECT, AUDITS_DIR, DONE, EV_RETRY, FIX_PLAN_CHEAP_TRIES, KIND_FIX_PLAN, PLAN_CHECK_RETRY
from .configuration.status_marks import FINDING_ID_KEY
from .examiner import blocking_findings
from .feature_entries import entry_of_step
from .fix_cover import left_out, round_texts
from .fix_round import check_note, failed_checks
from .open_findings import base_audit, listed, ref
from .plan_files import plan_digest
from .plan_rows import fix_bare_rows
from .plan_start_gate import fix_round_problems, start_blocking_problems
from .steps_fields import MD_SUFFIX, step_kind
from .util import append_event, read_text

_ROUND_RE = re.compile(r"-(\d+)$")
FULL_TEXTS = "The whole text of each finding the plan left out:"
CHECK_FRONT = (
    "Start check (read first): it refused your last plan. The tasks you wrote are still there: keep what is right, and correct or add the rest.\n{note}\n"
)


def _reports(w: str, audit: str) -> list[str]:
    """-> the kept reports of AUDIT in stage folder W, the newest round first: one a re-audit left out stands in an older report only."""
    names = [os.path.basename(path).removesuffix(MD_SUFFIX) for path in glob.glob(os.path.join(glob.escape(w), AUDITS_DIR, f"{audit}*{MD_SUFFIX}"))]
    own = [name for name in names if base_audit(name) == audit]
    return sorted(own, key=lambda name: int(found[1]) if (found := _ROUND_RE.search(name)) and name != audit else 1, reverse=True)


def _whole_text(w: str, row: dict) -> str:
    """-> the finding ROW as its audit wrote it in the report's list, not cut; the text of ROW when no report lists it by that id."""
    for name in _reports(w, row["audit"]):
        body = read_text(os.path.join(w, AUDITS_DIR, name + MD_SUFFIX))
        items = blocking_findings(body) if entry_of_step(row["audit"]) else listed(body)
        if text := next((str(item.get("text", "")) for item in items if item.get(FINDING_ID_KEY) == row["id"]), ""):
            return f"{text} (report {AUDITS_DIR}/{name}{MD_SUFFIX})"
    return row["text"]


def _note(w: str, evs: list[dict], step: str, probs: list[str]) -> str:
    """-> the note of the next run of fix-plan round STEP: the problems PROBS, then the whole text of each finding left out."""
    texts = [f"- `{ref(row)}` ({row['severity']}, {row['place']}): {_whole_text(w, row)}" for row in left_out(evs, step, round_texts(w, evs, step))]
    return "\n".join([*probs, *([FULL_TEXTS, *texts] if texts else [])])


def plan_check_after_report(w: str, log: str, evs: list[dict], d: dict, v: str) -> None:
    """The fix-plan architect report of dispatch D is in with verdict V: the start checks run on stage folder W at once. EVS holds the report. Problems go
    back as the note of one more run, FIX_PLAN_CHEAP_TRIES times since the last lead reset."""
    if d["role"] != ARCHITECT or step_kind(d) != KIND_FIX_PLAN or v != DONE:
        return
    unchanged = d.get("plan") == plan_digest(w)  # the round wrote no task: only its answers to the findings are left to check
    fix_bare_rows(w)  # the rows the round appended get their review value, so the start check and orch retry --field read them
    probs = ([] if unchanged else start_blocking_problems(w, fix_plan=True)) + fix_round_problems(w, evs, d["task"])
    if probs and failed_checks(evs, d["task"]) < FIX_PLAN_CHEAP_TRIES:
        append_event(log, {"ev": EV_RETRY, "task": d["task"], "note": _note(w, evs, d["task"], probs), PLAN_CHECK_RETRY: True})


def check_front(evs: list[dict], step: str) -> str:
    """-> the lines in front of the brief of fix-plan round STEP that say what its last plan got wrong, uncut; "" when the start check did not send it back."""
    note = check_note(evs, step)
    return CHECK_FRONT.format(note=note) if note else ""
