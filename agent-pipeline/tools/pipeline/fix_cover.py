"""A fix plan answers every blocking finding of its round by id, and puts the small notes in one task: the brief text that asks for it, and the start check
that reads it back.

A plan once made twelve tasks of the notes of a round and none of its six real findings, and a check per audit report did not see it. Here each finding
has a reference (`audit-sec/S1`): a task names it in its answers header, or the plan's report drops it with a reason. A task that names no finding is a
task of notes, whatever its text says, and a round has at most one."""

import os

from .configuration import AUDITS_DIR, EV_DISPATCH, EV_REPORT, EV_RETRY, EV_SKIP, ORCH_LOG, SEVERITY_NIT, WORK_DIR
from .configuration.entry_flow import ANSWERS_HEADER, FIX_COVER_PREFIX, FIX_NOTES_PREFIX
from .configuration.event_causes import EVENT_ASKED_KEY, EVENT_DROPPED_KEY
from .configuration.status_marks import MARK_DROPPED
from .feature_entries import entry_of_step
from .fix_round import round_tasks
from .nits_store import NitsError, read_nits, split_stage
from .open_findings import WHOLE_REPORT, base_audit, listing, named, ref
from .plan_files import read_entries
from .task_text import field
from .util import read_jsonl, read_text

DROPPED_KEYS = f' A finding you leave out as wrong stands in "{MARK_DROPPED}": [{{"id": "<audit>/<id>", "reason": "<why the code is right>"}}].'


def cover_clause(asked: list[dict]) -> str:
    """-> the fix-plan brief text that lists the findings ASKED and says how the plan answers each."""
    findings = (
        f" Plan these findings first; its report holds the whole text of each:\n{listing(asked)}\n"
        f"Every one gets an answer. A task that fixes it names it in the header line `{ANSWERS_HEADER}: <audit>/<id>` (several with commas). One that the code "
        f'proves wrong gets no task: put it in "{MARK_DROPPED}" of your report with the reason. A script sends back a plan that leaves one out '
        f"(`{FIX_COVER_PREFIX}`)."
        if asked
        else ""
    )
    return (
        findings + f" At most one task of this plan may name no {'finding of this list' if asked else 'blocking finding'}: the one sweep task that holds "
        f"every small note (`{FIX_NOTES_PREFIX}`)."
    )


def _note_line(i: str, item: dict) -> str:
    return f"- `{i}` ({item.get('file', '')}:{item.get('line', '')}): {item.get('text', '')}"


def notes_clause(notes: list[tuple[str, dict]]) -> str:
    """-> the fix-plan brief text for the review notes an audit answered `fix`, as (id, item) pairs; "" when there is none. The severity of an item decides:
    a nit goes into the sweep task, any other one may have a task of its own."""
    if not notes:
        return ""

    def lines(items):
        return "\n".join(_note_line(i, item) for i, item in items)

    small = [(i, item) for i, item in notes if item.get("severity") == SEVERITY_NIT]
    other = [(i, item) for i, item in notes if item.get("severity") != SEVERITY_NIT]
    sweep = (
        " The audits answered fix for these small notes. Put all of them in ONE sweep task, the last task of the plan, with one `Done:` item each and the "
        f"header line `{ANSWERS_HEADER}: <note id>, <note id>`; it depends on each fix task it shares a file with:\n{lines(small)}\n"
        if small
        else ""
    )
    older = f" The audits answered fix for these older defects too; a task names the ones it fixes in the same header line:\n{lines(other)}\n" if other else ""
    return sweep + older


def _runs(evs: list[dict], step: str) -> list[int]:
    """-> the indexes in EVS of the dispatches of fix-plan round STEP."""
    return [i for i, e in enumerate(evs) if e.get("ev") == EV_DISPATCH and e.get("task") == step]


def _skipped(evs: list[dict]) -> set[str]:
    """-> the audits of EVS that the owner skipped and did not run again."""
    last = {base_audit(str(e.get("task") or "")): e["ev"] for e in evs if e.get("ev") in (EV_SKIP, EV_RETRY)}
    return {task for task, ev in last.items() if ev == EV_SKIP}


def asked_of(evs: list[dict], step: str) -> list[dict] | None:
    """-> the findings the newest run of fix-plan round STEP was asked to answer, from the stage log EVS, without those of an audit the owner skipped since;
    None when its brief asked for none (a round of an older version, or one that answers no audit)."""
    runs = _runs(evs, step)
    asked = evs[runs[-1]].get(EVENT_ASKED_KEY) if runs else None
    if asked is None:
        return None
    skipped = _skipped(evs[runs[0] :])
    return [row for row in asked if row["audit"] not in skipped]


def drops_of(evs: list[dict], step: str, asked: list[dict]) -> dict[str, str]:
    """-> {reference: reason} of the findings ASKED that the reports of fix-plan round STEP leave out as wrong, over all its runs."""
    rows = [row for e in evs if e.get("ev") == EV_REPORT and e.get("task") == step for row in e.get(EVENT_DROPPED_KEY) or []]
    return {name: row["reason"] for row in rows for name in named(row["id"], asked)}


def dropped_entries(evs: list[dict], step: str) -> set[str]:
    """-> the backlog entries whose every examiner finding fix-plan round STEP leaves out as wrong."""
    asked = asked_of(evs, step) or []
    wrong = drops_of(evs, step, asked)
    due = {row["audit"] for row in asked if ref(row) not in wrong}
    return {entry for row in asked if row["audit"] not in due and (entry := entry_of_step(row["audit"]))}


def round_texts(d: str, evs: list[dict], step: str) -> dict[str, str]:
    """-> {task id: file text} of the tasks fix-plan round STEP added to stage folder D; a finished stage has deleted its files."""
    added = round_tasks(evs, step, [e["id"] for e in read_entries(d)])
    return {tid: text for tid in added if (text := read_text(os.path.join(d, f"{tid}.md")))}


def answered_by(text: str, asked: list[dict]) -> set[str]:
    """-> the references of ASKED that task file TEXT names in its answers header."""
    return {name for value in field(text, ANSWERS_HEADER) for name in named(value, asked)}


def notes_of(text: str) -> set[str]:
    """-> the words of the answers header of task file TEXT: the note ids among them are the notes the task takes."""
    return {word.strip(" `") for value in field(text, ANSWERS_HEADER) for word in value.split(",")}


def _asked_of_task(evs: list[dict], tid: str, now: list[str]) -> list[dict]:
    """-> the findings the newest fix-plan round that added task TID was asked to answer, from the stage log EVS; NOW: the task ids of the stage. [] for a
    planned task, and for a round of an older version."""
    asked = [(e["task"], e[EVENT_ASKED_KEY]) for e in reversed(evs) if e.get("ev") == EV_DISPATCH and e.get(EVENT_ASKED_KEY)]
    return next((found for step, found in asked if tid in round_tasks(evs, step, now)), [])


def _named_notes(root: str, stage: str, text: str) -> list[tuple[str, dict]]:
    """-> the stored review notes task file TEXT of STAGE names in its answers header, as (id, item) pairs."""
    names = notes_of(text)
    try:
        return [(i, item) for i, item in read_nits(root, split_stage(stage)[0]) if i in names]
    except NitsError:  # the fix-plan brief could not list them either
        return []


def findings_note(root: str, stage: str, tid: str) -> str:
    """-> the brief text with each finding that fix task TID names in its answers header, for its dev and its reviewer; "" when it names none."""
    folder = os.path.join(os.path.abspath(root), WORK_DIR, stage)
    text = read_text(os.path.join(folder, f"{tid}.md"))
    if not notes_of(text):
        return ""
    asked = _asked_of_task(read_jsonl(os.path.join(folder, ORCH_LOG)), tid, [e["id"] for e in read_entries(folder)])
    names = answered_by(text, asked)
    lines = [listing([row]) for row in asked if ref(row) in names]
    lines += [_note_line(i, item) for i, item in _named_notes(root, stage, text)]
    if not lines:
        return ""
    more = f" The report under {os.path.join(folder, AUDITS_DIR)}/ that the name before the slash gives holds the whole text." if names else ""
    return (
        f"\nFindings this task answers: the case of each must be right after the change, whatever the Done lines leave out.{more}\n" + "\n".join(lines) + "\n"
    )


def _older_defects(root: str, stage: str) -> set[str]:
    """-> the ids of the stored review findings of STAGE's feature that are no nit: a task for one is no task of notes."""
    try:
        return {i for i, item in read_nits(root, split_stage(stage)[0]) if item.get("severity") != SEVERITY_NIT}
    except NitsError:  # the brief could not list them either
        return set()


def left_out(evs: list[dict], step: str, texts: dict[str, str]) -> list[dict]:
    """-> the findings fix-plan round STEP was asked for that no task of TEXTS names and its reports do not drop."""
    asked = asked_of(evs, step) or []
    done = set(drops_of(evs, step, asked)).union(*(answered_by(text, asked) for text in texts.values()))
    # a whole report has nothing to name in an empty plan: the re-audit judges that report again
    return [row for row in asked if ref(row) not in done and (texts or row["id"] != WHOLE_REPORT)]


def cover_problems(root: str, stage: str, evs: list[dict], step: str, texts: dict[str, str]) -> list[str]:
    """-> the problems of fix-plan round STEP, TEXTS being the task files it added: one `fix-cover:` per finding it was asked for that no task names and its
    report does not drop, and one `fix-notes:` when more than one task names no finding."""
    asked = asked_of(evs, step)
    if asked is None:
        return []
    by_task = {tid: answered_by(text, asked) for tid, text in texts.items()}
    probs = [
        f"{FIX_COVER_PREFIX} no fix task has `{ANSWERS_HEADER}: {ref(row)}` ({row['severity']}: {row['text']}): plan it, or drop it with a reason in "
        f'"{MARK_DROPPED}" of your report when the code proves it wrong'
        for row in left_out(evs, step, texts)
    ]
    older = _older_defects(root, stage)
    small = [tid for tid, names in by_task.items() if not names and not notes_of(texts[tid]) & older]
    if len(small) > 1:
        probs.append(
            f"{FIX_NOTES_PREFIX} {', '.join(small)} name no blocking finding in `{ANSWERS_HEADER}:`: name the finding a task fixes, put all small notes in "
            f"{small[0]}, and remove each task left over with `cs-plan drop-task --stage {stage} --id N --into {small[0].removeprefix('task-')}`, "
            "which moves its notes"
        )
    return probs
