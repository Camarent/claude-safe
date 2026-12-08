"""The escalation gate before the Sonnet dev: the straight-to-Sonnet test (a PLAN GAP or a first no-edit ESCALATE), the local judge's one-way veto
and the reading of its verdict. Moved out of steps.py; steps.py re-exports the names. This module never imports pipeline.steps."""

import os
import re

from .configuration import (
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    FAIL,
    GATE_PLAN_ERROR,
    MODEL_SONNET,
    PHASES_DIR,
    PLAN_NOTES_FILE,
    RULES_FILE,
    project,
    repo_dir,
    tool_cmd,
)
from .stagedir import resolve_stage
from .steps_dispatch import gate_on
from .steps_history import failed_event, failing_reports, hint, script_ids
from .steps_review import _script
from .util import read_text
from .worktrees import job_diff, job_dirty, job_heads

PLAN_GAP_RE = re.compile(
    r"^\s*(?:VERDICT:\s*)?ESCALATE: PLAN GAP ?[:\-\u2013\u2014](?:\s*(missing|wrong-name|test-line|other)\s*:)?", re.MULTILINE
)  # a dev report line: the plan lacks something the task depends on (any separator: a Haiku dev wrote "PLAN GAP -"); group 1 is the optional cause tag of the new format, None on an old line


def _plan_gap(last):
    return last["verdict"] == ESCALATE and bool(PLAN_GAP_RE.search(read_text(last["file"])))


def _no_edit_first_run(a, task, mine, last):
    """True for the first dev run of the task that ESCALATEd with zero edits: the job worktree exists, has no commit against its base and no uncommitted file."""
    if last["verdict"] != ESCALATE or sum(1 for e in mine if e["ev"] == EV_DISPATCH and e["role"] == "dev") != 1:
        return False
    return bool(job_heads(a, task["id"])) and not job_diff(a, task["id"]) and not job_dirty(a, task["id"])


def straight_to_sonnet(a, task, mine) -> dict | None:
    """The dev ESCALATE report that ends `mine` when it goes straight to the Sonnet dev (a PLAN GAP, or a first run with no edit), else None: no more Haiku tries, no judge gate."""
    last = mine[-1] if mine else None
    if last and last["ev"] == EV_REPORT and last.get("role") == "dev" and (_plan_gap(last) or _no_edit_first_run(a, task, mine, last)):
        return last
    return None


GATE_FAILURES = 3


def _paid_dev_retry(r):
    """True for the step that starts paying for Sonnet on the dev ladder: the Sonnet dev."""
    return bool(r) and r.get("action") == "dispatch" and r.get("agent") == "dev" and r.get("model") == MODEL_SONNET


def _after_task_gates_red(mine):
    """True when the last event is a task-gates report: the judge reads dev/reviewer/test failures, not gate output."""
    return bool(mine) and mine[-1].get("id") in script_ids(mine, "task gates")


def _judge_applies(a, task, mine, r):
    """The judge reads only a failure that goes to the Sonnet dev: not gate output, a PLAN GAP or a first-run no-edit ESCALATE."""
    return gate_on(a) and _paid_dev_retry(r) and not _after_task_gates_red(mine) and not straight_to_sonnet(a, task, mine)


def _gate(a, task, mine, rid, r):
    """One-way veto before the Sonnet dev: the local judge reads the failure once; a FAIL (no model can fix it by editing) sends the task to the lead, anything else leaves `r` as it was."""
    f = failed_event(mine) if _judge_applies(a, task, mine, r) else None
    if not f:
        return r
    return _gate_after_failure(a, task, mine, rid, f, r)


def _gate_after_failure(a, task, mine, rid, f, r):
    """The judge step after the live failure F: dispatch the gate script first, then veto on its FAIL, else `r` as it was."""
    after = _events_after(mine, f)
    gate = next((e for e in after if e["ev"] == EV_DISPATCH and (e.get("why") or "").startswith("escalation gate")), None)
    if gate is None:
        return _gate_script(a, task, mine, rid)
    rep = next((e for e in after if e["ev"] == EV_REPORT and e["id"] == gate["id"]), None)
    if rep and rep["verdict"] == FAIL:
        return _gate_veto(a, task, f, rep)
    return r


def _events_after(mine, f):
    return mine[max(i for i, e in enumerate(mine) if e is f) + 1 :]


def _gate_files(a):
    """-> the optional judge inputs as flags: the stage's plan-notes.md (the feature dir of a phase stage) and the project repo's AGENTS.md; a missing file is left out."""
    sd = resolve_stage(getattr(a, "dir", "."), a.stage, strict=False, phases=True)
    feat = os.path.dirname(os.path.dirname(sd)) if os.path.basename(os.path.dirname(sd)) == PHASES_DIR else sd
    notes = os.path.join(feat, PLAN_NOTES_FILE)
    rules = os.path.join(repo_dir(getattr(a, "dir", "."), project(getattr(a, "dir", "."))), RULES_FILE)
    return "".join(f" {flag} {path}" for flag, path in (("--notes", notes), ("--rules", rules)) if os.path.isfile(path))


def _gate_script(a, task, mine, rid):
    return _script(
        task,
        rid,
        "escalation gate (lp judge, one-way veto); FAIL = no stronger model can fix this, the task goes to the lead",
        f"{tool_cmd('localmodel/escalation_gate.py')} --stage {a.stage} --task {task['id']} --dir {getattr(a, 'dir', '.')} "
        + " ".join(
            f"--failure {e['file']}" for e in failing_reports(mine)[-GATE_FAILURES:]
        )  # the last few reds, oldest first: the last is the live failure, the others only context
        + _gate_files(a),
    )


GATE_VERDICT_RE = re.compile(r"^judge FAIL(?: \[(\w+)\])?: ?(.*)$")


GATE_FALLBACK_TAG = "gate-veto-fallback"  # session tag and metrics id of the Haiku answer when the judge report marks the local model down


def _haiku_veto(a):
    """The Haiku fallback of the veto: one metered headless session over the judge report, one metrics row."""
    from .context_fallback import haiku_answer
    from .ctx import Ctx
    from .run import Run

    c = Ctx(Run(stage=a.stage, dir=getattr(a, "dir", "."), session=getattr(a, "session", None)))
    return lambda prompt: haiku_answer(a, c, getattr(a, "dir", "."), prompt, tag=GATE_FALLBACK_TAG)


def _gate_veto(a, task, f, rep, haiku=None):
    text = read_text(rep["file"])
    line = [*text.split("\n", 2), "", ""][1]
    m = GATE_VERDICT_RE.match(line)
    kind, why = (m[1] or "", m[2]) if m else ("", line)
    if "local model down" in text:  # the judge FAILed with the local model down: one metered Haiku session confirms the veto reason
        filled = (haiku if haiku is not None else _haiku_veto(a))(f"Escalation gate FAIL report:\n{text[:2000]}")
        if filled:
            why = filled[:300]
    what = (
        f"plan error: {why.removeprefix('plan error:').strip()[:300]}; the brief must change"
        if kind == GATE_PLAN_ERROR
        else f"escalation vetoed by the local judge ({(kind + ': ') if kind else ''}{why[:300] or 'no reason'})"
    )
    return {"action": "ask_main", "message": f"{task['id']}: {what}; failure {f['file']}, gate {rep['file']}" + hint(a, task["id"])}
