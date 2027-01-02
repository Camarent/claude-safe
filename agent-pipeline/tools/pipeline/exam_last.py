"""The one extra round for a proved finding that the second look of an examiner still finds, and what becomes of its entry after that.

The second look says FIXES and each finding it leaves open is proved by a script: a script writes one more fix task per finding (exam_fix), which runs on the
dev ladder from its cheapest model and never above it (dev_rung), and the proof scripts run again. A script that still shows a fault gives the fixer its one
session as the last resort, when one may run, and then ends the entry as not met. All gone ends it
as met, without a model, when the fix stayed in the files of the findings; otherwise an examiner judges the fix as after the first round.

An entry that is not met lands with the rest of its stage and is never closed: the PR, the merge message and the backlog name it (webskip.unmet). The lead is
asked when its code cannot be told from that of another entry, or when nothing else of the stage is met. A finding without a proof goes to the lead."""

import os
from collections.abc import Callable, Iterator, Sequence

from . import exam_again, exam_fix
from .audit_intake import open_rows
from .configuration import CLEAN, EV_DISPATCH, EV_REPORT, FIXES, VERDICT_PREFIX, WORK_DIR, repo_dir
from .configuration.entry_flow import EXAM_AGAIN_SUFFIX, EXAM_FIX_DIFF_FILE, EXAM_MET, EXAMINER_STEP_PREFIX, RERUN_FIXED, UNCHECKED_KEY
from .configuration.event_causes import EVENT_ASKED_KEY
from .configuration.exam_batches import SCENARIO_COVERS, SCENARIO_DOES, SCENARIO_RAN, SCENARIOS_KEY
from .configuration.exam_fixes import EXAM_LAST_PLAN, EXAM_UNMET_WAY_OUT, LAST_PLAN_WHY, UNMET_ALONE, UNMET_FILES_SHOWN, UNMET_SHARED, UNMET_UNKNOWN
from .configuration.status_marks import ANSWER_FIXED, FINDING_ID_KEY, MARK_EARLIER, MARK_EXAMINATION, MARK_VERDICT
from .configuration.verdicts import EXAMINER, NOT_CHECKED
from .exam_again import FIRST_ROUND, LAST_ROUND, looked, read_record, script_look, states
from .exam_scripts import script_of
from .exam_tasks import code_patches, feature_tasks, files_in, is_document, is_test
from .feature_entries import entry_of_step
from .last_resort import fixer_due
from .report_marks import status_fence
from .steps_history import history
from .steps_phase import last_verdict
from .task_text import is_audit_fix
from .util import read_text
from .webskip import newest_of

_MET_WHY = "each proof script says the fault is gone, and the fix stayed in the files of the findings: met without a model call"


def _newest(evs: list[dict], ev: str, step_id: str) -> int:
    return max((i for i, e in enumerate(evs) if e.get("ev") == ev and e.get("task") == step_id), default=-1)


def takes(a, evs: list[dict], k: str) -> bool:
    """-> True when the extra round takes, or took, the entry of first look K: its second look says FIXES and leaves nothing open but proved findings. There
    is one such round: a second look that runs again after it goes to the lead."""
    again = k + EXAM_AGAIN_SUFFIX
    mine = history(evs, again)
    if not mine or mine[-1]["ev"] != EV_REPORT or mine[-1]["verdict"] != FIXES:
        return False
    at = _newest(evs, EV_DISPATCH, EXAM_LAST_PLAN)
    if at < 0:
        return exam_fix.all_proved(a, open_rows(a, evs, again))
    return _newest(evs, EV_REPORT, again) < at and any(row["audit"] == k for row in evs[at].get(EVENT_ASKED_KEY) or ())


def _go_on(steps: list[dict], stops: Callable[[str], str | None]) -> list[dict]:
    """-> STEPS, where a FIXES of a look ends its step too, unless STOPS says for its step id how the ask of it goes on ("": as the step says itself)."""
    found = []
    for st in steps:
        why = stops(st["id"])
        found.append({**st, "ok": {*st["ok"], FIXES}} if why is None else {**st, "way_out": why} if why else st)
    return found


def second_looks(a, cfg, evs: list[dict], looks: Sequence[str]) -> list[dict]:
    """-> the steps of the second looks after the first looks LOOKS. A FIXES the extra round takes stops nothing."""
    taken = {k + EXAM_AGAIN_SUFFIX for k in looks if takes(a, evs, k)}
    return _go_on(exam_again.looks_again(a, cfg, evs, looks, FIRST_ROUND), lambda sid: None if sid in taken else "")


def _in_place(a, cfg, k: str, asked: list[dict]) -> bool:
    """-> True when the code the fix of the entry of K changed is all in the files of the findings ASKED; a test and a document may be anywhere. A fix whose
    diff is not known is nowhere."""
    stage_dir, entry = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage), entry_of_step(k)
    below = os.path.relpath(os.path.abspath(repo_dir(a.dir, cfg)), os.path.abspath(a.dir))
    diff = files_in(read_text(exam_again.audit_file(a, EXAM_FIX_DIFF_FILE.format(entry=entry))))
    changed = [os.path.normpath(os.path.join(below, name)) for name in diff]
    full = looked(a, k)
    own = {name for row in asked for name in exam_fix.finding_files(stage_dir, entry, full.get(row["id"], row)["text"], changed)}
    return bool(changed) and all(name in own or is_test(name) or is_document(cfg, name) for name in changed)


def _all_gone(a, k: str, asked: list[dict]) -> bool:
    now = states(a, entry_of_step(k))
    return bool(asked) and all(now.get(row["id"]) == RERUN_FIXED for row in asked)


def blocker(a, cfg, entry: str, others_met: bool) -> str:
    """-> why ENTRY, which is not met, may not land with the rest without a word of the lead; "" when it may. OTHERS_MET: another entry of the stage is."""
    if not others_met:
        return UNMET_ALONE
    tasks = feature_tasks(a, cfg)
    own = {p.name for p in code_patches(cfg, [t for t in tasks if entry in t.entries])}
    if not own:
        return UNMET_UNKNOWN
    shared: dict[str, set[str]] = {}
    for t in tasks:
        # a planned task that names no entry may serve any of them
        if theirs := t.entries - {entry} or (set() if t.entries or is_audit_fix(t.text) else {t.ref}):
            for name in own & {p.name for p in code_patches(cfg, [t])}:
                shared.setdefault(name, set()).update(theirs)
    if not shared:
        return ""
    names = sorted(shared)
    files = ", ".join(names[:UNMET_FILES_SHOWN]) + (f" and {len(names) - UNMET_FILES_SHOWN} more" if len(names) > UNMET_FILES_SHOWN else "")
    return UNMET_SHARED.format(files=files, others=", ".join(sorted(set().union(*shared.values()))))


def _last_looks(a, cfg, evs: list[dict], looks: Sequence[str]) -> list[dict]:
    """-> the steps of the looks after the extra round on the first looks LOOKS."""
    asked = {k: open_rows(a, evs, k + EXAM_AGAIN_SUFFIX) for k in looks}
    gone = [k for k in looks if _all_gone(a, k, asked[k]) and _in_place(a, cfg, k, asked[k])]
    steps = [script_look(a, k, asked[k], LAST_ROUND, "met", _MET_WHY) for k in gone]
    steps += exam_again.looks_again(a, cfg, evs, [k for k in looks if k not in gone], LAST_ROUND)
    some_met = any(e.get("verdict") in (CLEAN, NOT_CHECKED) for e in newest_of(evs).values())

    def stops(sid: str) -> str | None:
        if not sid.startswith(EXAMINER_STEP_PREFIX) or last_verdict(evs, sid) != FIXES:
            return ""
        if fixer_due(a, sid):  # the fixer gets one session on it before it lands as not met
            return ""
        why = blocker(a, cfg, entry_of_step(sid), some_met)
        return EXAM_UNMET_WAY_OUT.format(why=why, step=sid) if why else None

    return _go_on(steps, stops)


def last_round(a, cfg, evs: list[dict], looks: Sequence[str]) -> Iterator[list[dict]]:
    """The extra round for the entries of the first looks LOOKS that it takes: the plan by script, the rerun of the scripts and the last looks."""
    due = [k for k in looks if takes(a, evs, k)]
    if not due:
        return
    asked = [row for k in due for row in open_rows(a, evs, k + EXAM_AGAIN_SUFFIX)]
    yield [exam_fix.plan_step(a, EXAM_LAST_PLAN, asked, LAST_PLAN_WHY)]
    yield exam_again.rerun_steps(a, cfg, evs, due, LAST_ROUND)
    yield _last_looks(a, cfg, evs, due)


def met_report(a, k: str, asked: list[dict]) -> str:
    """-> the report of the look after the extra round on first look K when each finding of ASKED is gone: one scenario per finding, its proof script."""
    entry = entry_of_step(k)
    stage_dir = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage)
    rows, full = read_record(a, entry)["findings"], looked(a, k)
    covers = files_in(read_text(exam_again.audit_file(a, EXAM_FIX_DIFF_FILE.format(entry=entry))))
    scenarios = [
        {
            SCENARIO_DOES: f"{row['id']}: {full.get(row['id'], row)['text']}: {rows[row['id']]['said']}",
            SCENARIO_RAN: script_of(stage_dir, entry, row["id"])[0] or f"the proof script of {row['id']}",
            SCENARIO_COVERS: covers,
        }
        for row in asked
    ]
    exam = {"status": EXAM_MET, UNCHECKED_KEY: [], "findings": [], SCENARIOS_KEY: scenarios}
    answers = [{FINDING_ID_KEY: row["id"], "answer": ANSWER_FIXED, "reason": rows[row["id"]]["said"]} for row in asked]
    lines = "\n".join(f"- {entry} {row['id']} {RERUN_FIXED}: {rows[row['id']]['said']}" for row in asked)
    return f"{VERDICT_PREFIX}{CLEAN}\n# {EXAMINER}, by script: no model call\n{lines}\n\n" + status_fence(
        {MARK_VERDICT: CLEAN, MARK_EXAMINATION: exam, MARK_EARLIER: answers}
    )
