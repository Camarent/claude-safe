"""A fix plan answers every blocking finding of its round by id and plans nothing else: the brief text that asks for it, and the start check that reads it
back.

A plan once made twelve tasks of the notes of a round and none of its six real findings, and a check per audit report did not see it. Here each finding
has a reference (`audit-sec/S1`): a task names it in its answers header, or the plan's report drops it with a reason. A task that names no finding is
refused. A small note never gets a task: one that an audit wants fixed goes to the backlog (nits_store.file_feature_nits)."""

import os

from .configuration import AUDIT_STEP_PREFIX, AUDITS_DIR, EV_DISPATCH, EV_REPORT, EV_RETRY, EV_SKIP, ORCH_LOG, WORK_DIR
from .configuration.entry_flow import ANSWERS_HEADER, FIX_COVER_PREFIX, FIX_EXTRA_PREFIX, LIMIT_RULE
from .configuration.event_causes import EVENT_ASKED_KEY, EVENT_DROPPED_KEY, EVENT_FINDINGS_ONLY_KEY
from .configuration.status_marks import MARK_DROPPED
from .feature_entries import entry_of_step
from .fix_round import round_tasks
from .open_findings import WHOLE_REPORT, base_audit, listing, named, ref
from .plan_files import read_entries
from .task_text import field
from .util import read_jsonl, read_text

DROPPED_KEYS = f' A finding you leave out as wrong stands in "{MARK_DROPPED}": [{{"id": "<audit>/<id>", "reason": "<why the code is right>"}}].'


def cover_clause(asked: list[dict]) -> str:
    """-> the fix-plan brief text that lists the findings ASKED and says how the plan answers each."""
    return (
        f" Plan these findings and nothing else; its report holds the whole text of each:\n{listing(asked)}\n"
        f"Every one gets an answer. A task that fixes it names it in the header line `{ANSWERS_HEADER}: <audit>/<id>` (several with commas), the reference "
        f'as listed here. One that the code proves wrong gets no task: put it in "{MARK_DROPPED}" of your report with the reason. A script sends back a plan '
        f"that leaves one out (`{FIX_COVER_PREFIX}`), and one with a task that names none of them (`{FIX_EXTRA_PREFIX}`): a small note (severity nit) gets no "
        "task, a script files it to the backlog." + LIMIT_RULE
    )


def _runs(evs: list[dict], step: str) -> list[int]:
    """-> the indexes in EVS of the dispatches of fix-plan round STEP."""
    return [i for i, e in enumerate(evs) if e.get("ev") == EV_DISPATCH and e.get("task") == step]


def _skipped(evs: list[dict]) -> set[str]:
    """-> the audits of EVS that the owner skipped and did not run again."""
    last = {base_audit(str(e.get("task") or "")): e["ev"] for e in evs if e.get("ev") in (EV_SKIP, EV_RETRY)}
    return {task for task, ev in last.items() if ev == EV_SKIP}


def _asked_rows(evs: list[dict], step: str) -> list[dict] | None:
    """-> every finding the newest run of fix-plan round STEP was asked to answer, from the stage log EVS; None when its brief asked for none (a round of an
    older version)."""
    runs = _runs(evs, step)
    return evs[runs[-1]].get(EVENT_ASKED_KEY) if runs else None


def asked_of(evs: list[dict], step: str) -> list[dict] | None:
    """-> the findings of _asked_rows without those of an audit the owner skipped since."""
    asked = _asked_rows(evs, step)
    if asked is None:
        return None
    skipped = _skipped(evs[_runs(evs, step)[0] :])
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


def asked_of_task(evs: list[dict], tid: str, now: list[str]) -> list[dict]:
    """-> the findings the newest fix-plan round that added task TID was asked to answer, from the stage log EVS; NOW: the task ids of the stage. [] for a
    planned task, and for a round of an older version."""
    asked = [(e["task"], e[EVENT_ASKED_KEY]) for e in reversed(evs) if e.get("ev") == EV_DISPATCH and e.get(EVENT_ASKED_KEY)]
    return next((found for step, found in asked if tid in round_tasks(evs, step, now)), [])


def findings_note(root: str, stage: str, tid: str) -> str:
    """-> the brief text with each finding that fix task TID names in its answers header, for its dev and its reviewer; "" when it names none."""
    folder = os.path.join(os.path.abspath(root), WORK_DIR, stage)
    text = read_text(os.path.join(folder, f"{tid}.md"))
    if not field(text, ANSWERS_HEADER):
        return ""
    asked = asked_of_task(read_jsonl(os.path.join(folder, ORCH_LOG)), tid, [e["id"] for e in read_entries(folder)])
    names = answered_by(text, asked)
    lines = [listing([row]) for row in asked if ref(row) in names]
    if not lines:
        return ""
    of_audit = any(name.startswith(AUDIT_STEP_PREFIX) for name in names)
    more = f" The report under {os.path.join(folder, AUDITS_DIR)}/ that the name before the slash gives holds the whole text." if of_audit else ""
    return (
        f"\nFindings this task answers: the case of each must be right after the change, whatever the Done lines leave out.{more}\n" + "\n".join(lines) + "\n"
    )


def left_out(evs: list[dict], step: str, texts: dict[str, str]) -> list[dict]:
    """-> the findings fix-plan round STEP was asked for that no task of TEXTS names and its reports do not drop."""
    asked = asked_of(evs, step) or []
    done = set(drops_of(evs, step, asked)).union(*(answered_by(text, asked) for text in texts.values()))
    # a whole report has nothing to name in an empty plan: the re-audit judges that report again
    return [row for row in asked if ref(row) not in done and (texts or row["id"] != WHOLE_REPORT)]


def cover_problems(evs: list[dict], step: str, texts: dict[str, str]) -> list[str]:
    """-> the problems of fix-plan round STEP, TEXTS being the task files it added: one `fix-cover:` per finding it was asked for that no task names and its
    report does not drop."""
    return [
        f"{FIX_COVER_PREFIX} no fix task has `{ANSWERS_HEADER}: {ref(row)}` ({row['severity']}: {row['text']}): plan it, or drop it with a reason in "
        f'"{MARK_DROPPED}" of your report when the code proves it wrong'
        for row in left_out(evs, step, texts)
    ]


def held_to_findings(evs: list[dict], step: str, texts: dict[str, str]) -> bool:
    """-> True when fix-plan round STEP may hold nothing but tasks that answer its findings: its newest brief said so (a round of an older version did not),
    and none of its tasks TEXTS has started, so a stage under way never stops on a rule its plan passed or never saw."""
    runs = _runs(evs, step)
    started = {e.get("task") for e in evs if e.get("ev") == EV_DISPATCH}
    return bool(runs) and bool(evs[runs[-1]].get(EVENT_FINDINGS_ONLY_KEY)) and started.isdisjoint(texts)


def extra_problems(evs: list[dict], step: str, texts: dict[str, str]) -> list[str]:
    """-> one `fix-extra:` problem per task of TEXTS that names no finding fix-plan round STEP was asked for."""
    asked = _asked_rows(evs, step)
    if asked is None:
        return []
    return [
        f"{FIX_EXTRA_PREFIX} {tid} names no finding of this round in `{ANSWERS_HEADER}:`: name the one it fixes, or remove the task with "
        f"`cs-plan drop-task --id {tid.rsplit('-', 1)[-1]}`: a fix plan holds nothing else, and a small note goes to the backlog"
        for tid, text in texts.items()
        if not answered_by(text, asked)
    ]
