"""The examiner sessions: each holds the looks at several backlog entries, and each look keeps a step of its own.

A look (`audit-exam-L7`, second look `audit-exam-L7-2`) is what every reader of the stage log knows: it has the verdict and the findings of one entry. The
session that did the work is another step (`exam-s1`). It writes one block per look; the step of the look then takes its block, by script. A look without a
block goes to a next session. A retry of a look makes its block old, so the entry is examined again."""

import os
import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from . import excused, plan_criteria
from .audit_fix_plan import earlier_ask
from .audit_format import audit_base, stage_work_branch
from .backlog_file import backlog_store
from .configuration import (
    CLEAN,
    DONE,
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    EV_SKIP,
    EXAMINER_MODEL,
    FAIL,
    FIXES,
    MANUAL_RETRY_KEY,
    REPORTS_DIR,
    SCRIPT,
    WORK_DIR,
    tool_cmd,
)
from .configuration.event_causes import EVENT_ASKED_KEY
from .configuration.exam_batches import (
    EXAM_LOOKS_KEY,
    EXAM_PACK_STEP,
    EXAM_PART_FILE,
    EXAM_SESSION_STEP,
    TRIAGE_CLASS,
    TRIAGE_LIGHT,
)
from .configuration.verdicts import EXAMINER, NOT_CHECKED
from .entry_leftovers import filed_clause
from .exam_blocks import block_path
from .exam_groups import Load, groups
from .exam_pack import branch_head, pack_path, read_packs
from .exam_proof import SCENARIOS_SHAPE
from .examiner import entry_part, place_part, report_part
from .feature_entries import entry_of_step, feature_folder
from .steps_history import history
from .steps_phase import last_verdict, step
from .util import append_event, paths, work_path, write_text

PACK_TOOL, TAKE_TOOL = "pipeline/exam_pack.py", "pipeline/exam_blocks.py"
_PACK_RULE = (
    "Each file holds what a script knows about its entry: its line, the Done lines, changes and reports of its tasks, the changed functions as the branch has "
    "them now, the nearest places that call them, and the changed tests. What did not fit is named at its end. "
    "Work from it. Open other code only for a question it leaves, and no file again that it shows.\n"
)
_NO_PACK = " No script pack of this entry could be made: find what changed for it in the diff of the stage.\n"
_OLD_PACK = (
    " The branch moved and no new pack of this entry could be made. The file {pack} shows older code: do not work from it, find what changed for the "
    "entry in the diff of the stage.\n"
)
_BATCH_RULE = (
    "Take the entries one at a time, in this order, and read the file of an entry only when you reach it. Each entry gets its own report: add the field "
    '"entry": "<its id>" to the JSON object, run the report command, then go on with the next one; the command says which are left. Judge each entry by its '
    "own line: what you did for one proves nothing for another. An entry you do not reach goes to another session: never report one you did not run.\n"
)


@dataclass(frozen=True, slots=True)
class Look:
    """One look at an entry that is asked for: its step id, the earlier findings it must answer, its part of the brief, the pack file that stands for that
    part ("" for none), the characters it makes its session read, what else decides its session, and the note of the retry that asked for it."""

    sid: str
    why: str
    text: str
    asked: list[dict] = field(default_factory=list)
    pack: str = ""
    chars: int = 0
    files: frozenset[str] = frozenset()
    deep: bool = True
    note: str = ""


def _newest_retry(evs: Sequence[dict], look: str) -> int:
    """-> the index of the newest event that asks for LOOK again, -1 for none. A restart of the driver runs a cut script step again: that retry names a
    dispatch without a report, and the examination before it stands."""
    told = {e.get("id") for e in evs if e["ev"] == EV_REPORT}
    asked = (i for i, e in enumerate(evs) if e["ev"] == EV_RETRY and e.get("task") == look and (not e.get("id") or e["id"] in told))
    return max(asked, default=-1)


def _held(evs: Sequence[dict], look: str) -> list[tuple[int, dict]]:
    """-> (index, dispatch event) of each session that held LOOK since its last retry, oldest first."""
    since = _newest_retry(evs, look)
    return [(i, e) for i, e in enumerate(evs) if i > since and e["ev"] == EV_DISPATCH and look in (e.get(EXAM_LOOKS_KEY) or {})]


def _ended(evs: Sequence[dict], at: int) -> bool:
    """-> True when the session dispatched at index AT of EVS runs no more."""
    return any(e.get("task") == evs[at]["task"] and e["ev"] in (EV_REPORT, EV_RETRY, EV_SKIP) for e in evs[at + 1 :])


def _block(stage_dir: str, evs: Sequence[dict], look: str, head: str) -> str:
    """-> the newest block of LOOK that counts: of an ended session that started at commit HEAD of the stage branch, and not older than a retry of the look;
    "" when there is none. An examination of an older commit says nothing about the code now. A commit git does not know ("") rules nothing out."""
    made = (block_path(stage_dir, e["id"], look) for i, e in reversed(_held(evs, look)) if _ended(evs, i) and (not head or e.get("head") in (None, "", head)))
    return next((path for path in made if os.path.isfile(path)), "")


def _misses(stage_dir: str, evs: Sequence[dict], look: str) -> int:
    """-> how many ended sessions held LOOK and left it without a block."""
    return sum(1 for i, e in _held(evs, look) if _ended(evs, i) and not os.path.isfile(block_path(stage_dir, e["id"], look)))


def _stage_dir(a) -> str:
    return os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage)


def _take_step(a, look: Look, block: str, ok: set[str]) -> dict:
    """-> the step of LOOK itself: a script that hands its BLOCK over as the report of an examiner."""
    report = os.path.join(_stage_dir(a), REPORTS_DIR, "report-{rid}.md")
    command = f"{tool_cmd(TAKE_TOOL)} --report {shlex.quote(report)} --block {shlex.quote(block)}"
    return {**step(look.sid, SCRIPT, None, command, ok, None, look.why), "role": EXAMINER, EVENT_ASKED_KEY: look.asked}


def _part(a, look: Look, alone: bool) -> str:
    """-> the brief text of LOOK: its pack file, its own text when it is ALONE, else a file with that text."""
    note = f"  Lead note on {entry_of_step(look.sid)} (read first): {look.note}\n" if look.note else ""
    if look.pack:
        return f"- {entry_of_step(look.sid)}: the file `{look.pack}` ({look.chars} characters).{look.text}\n{note}"
    if alone:
        return look.text + ("\n" + note if note else "")
    path = work_path(_stage_dir(a), EXAM_PART_FILE.format(look=look.sid), create=True)
    write_text(path, look.text)
    return f"- {entry_of_step(look.sid)}: the file `{path}` ({len(look.text)} characters).\n{note}"


def brief(a, cfg, looks: Sequence[Look], head: str) -> str:
    """-> the brief of the session for LOOKS; HEAD says what the looks are for."""
    alone = len(looks) == 1
    return (
        f"Stage {a.stage}: {head} Follow the method of your agent file{'' if alone else ' for each entry'}. "
        + place_part(a, cfg)
        + ("\n" if alone else f"\nThe {len(looks)} entries:\n")
        + "".join(_part(a, look, alone) for look in looks)
        + (_PACK_RULE if any(look.pack for look in looks) else "")
        + ("" if alone else _BATCH_RULE)
        + report_part(a, cfg, [entry_of_step(look.sid) for look in looks], SCENARIOS_SHAPE)
    )


def _skip_looks(a, evs: list[dict], sid: str, looks: Sequence[str], note: str) -> None:
    """The lead skipped session SID with NOTE: its LOOKS are skipped with it, as a skip of each would do. None of them counts as examined (webskip)."""
    for look in looks:
        event = {"ev": EV_SKIP, "task": look, "note": f"{note or 'no reason given'} (skip of its session {sid})"}
        append_event(paths(a)[1], event)
        evs.append(event)


def _sessions(evs: list[dict], suffix: str) -> list[str]:
    """-> the step ids of the sessions of SUFFIX that were dispatched, each once, in order."""
    form = re.compile(re.escape(EXAM_SESSION_STEP).replace(r"\{n\}", r"\d+").replace(r"\{suffix\}", re.escape(suffix)))
    return [sid for sid in dict.fromkeys(str(e.get("task")) for e in evs if e["ev"] == EV_DISPATCH) if form.fullmatch(sid)]


def _still_held(evs: list[dict], at: int, waiting: set[str]) -> set[str]:
    """-> the looks of WAITING in the session dispatched at index AT of EVS, without those asked for again since."""
    return {look for look in evs[at].get(EXAM_LOOKS_KEY) or {} if look in waiting and _newest_retry(evs, look) < at}


def _started(a, evs: list[dict], suffix: str, waiting: set[str]) -> tuple[list[dict], set[str]]:
    """-> (the steps of the sessions of SUFFIX that run or stopped without a block, the looks of WAITING they still hold)."""
    steps, held = [], set()
    for sid in _sessions(evs, suffix):
        mine = history(evs, sid)
        if not mine or (mine[-1]["ev"] == EV_REPORT and mine[-1]["verdict"] == DONE):
            continue
        at = max(i for i, e in enumerate(evs) if e["ev"] == EV_DISPATCH and e.get("task") == sid)
        looks = _still_held(evs, at, waiting)
        if mine[-1]["ev"] == EV_SKIP:
            _skip_looks(a, evs, sid, sorted(looks), str(mine[-1].get("note") or ""))
            held |= looks
        elif looks or mine[-1]["ev"] == EV_DISPATCH:
            steps.append(step(sid, EXAMINER, None, "", {DONE}))
            held |= looks
    return steps, held


def _free_ids(evs: list[dict], suffix: str):
    """-> the step ids for new sessions of SUFFIX. One whose session was asked for again is free: so the one free rerun of a step stays one."""
    n = 0
    while True:
        n += 1
        if not history(evs, sid := EXAM_SESSION_STEP.format(n=n, suffix=suffix)):
            yield sid


def waiting(a, evs: Sequence[dict], looks: Sequence[str], head: str) -> list[str]:
    """-> those of the step ids LOOKS that have neither a report or skip nor a block to take at commit HEAD of the stage branch."""
    return [look for look in looks if not history(list(evs), look) and not _block(_stage_dir(a), evs, look, head)]


def _lead_note(evs: Sequence[dict], look: str) -> str:
    """-> the newest note on a retry of LOOK that a person or the fixer asked for; "" without one. The driver's own reruns write notes for the log only."""
    return next((str(e["note"]) for e in reversed(evs) if e["ev"] == EV_RETRY and e.get("task") == look and e.get(MANUAL_RETRY_KEY) and e.get("note")), "")


def steps(a, cfg, evs: list[dict], looks: Sequence[Look], ok: set[str], head: str, suffix: str = "", ready: bool = True) -> list[dict]:
    """-> the steps the looks LOOKS need now: the step of each that has its result, and the sessions for the others, batched. The phase is not finished while
    a look has no result, as its session is in the list. HEAD opens the brief of a session. Not READY: no new session starts yet."""
    now = branch_head(a, cfg)
    left = set(waiting(a, evs, [look.sid for look in looks], now))
    found = [_take_step(a, look, _block(_stage_dir(a), evs, look.sid, now), ok) for look in looks if look.sid not in left]
    sessions, held = _started(a, evs, suffix, left)
    found += sessions
    if not ready:
        return found
    open_looks = {look.sid: replace(look, note=_lead_note(evs, look.sid)) for look in looks if look.sid in left - held}
    loads = [Load(k, x.chars or len(x.text), x.files, x.deep, _misses(_stage_dir(a), evs, k)) for k, x in open_looks.items()]
    for sid, group in zip(_free_ids(evs, suffix), groups(loads), strict=False):
        mine = [open_looks[load.look] for load in group]
        why = f"{mine[0].why}; entries {', '.join(entry_of_step(x.sid) for x in mine)}"
        session = step(sid, EXAMINER, EXAMINER_MODEL, brief(a, cfg, mine, head), {DONE}, None, why)
        found.append({**session, "head": now, EXAM_LOOKS_KEY: {x.sid: x.asked for x in mine}})  # the commit it examines: an older block is not taken
    return found


def _pack_steps(a, evs: list[dict], left: Sequence[str], head: str) -> tuple[list[dict], bool]:
    """-> (the script step that writes the packs, whether the sessions may start). It runs again for the looks LEFT when the pack of one is not of commit
    HEAD of the stage branch. A run that failed stops nothing and is not repeated: the brief then says that there is no pack."""
    if not left and not history(evs, EXAM_PACK_STEP):
        return [], True  # every look is settled, by a version without packs
    packs = read_packs(_stage_dir(a))
    if last_verdict(evs, EXAM_PACK_STEP) == DONE and any(_is_old(packs.get(entry_of_step(look)), head) for look in left):
        event = {"ev": EV_RETRY, "task": EXAM_PACK_STEP, "note": "the branch moved: the packs are made again on the current head"}
        append_event(paths(a)[1], event)
        evs.append(event)
    entries = " ".join(entry_of_step(look) for look in left)
    command = f"{tool_cmd(PACK_TOOL)} --dir {shlex.quote(os.path.abspath(a.dir))} --stage {shlex.quote(a.stage)} {entries}"
    made_now = any(e["ev"] in (EV_REPORT, EV_SKIP) for e in history(evs, EXAM_PACK_STEP))
    return [step(EXAM_PACK_STEP, SCRIPT, None, command, {DONE, FAIL}, None, "before the examiners: what a script knows about each entry")], made_now


def _is_old(row: dict | None, head: str) -> bool:
    """-> True when the pack of record ROW shows another commit than HEAD."""
    return bool(row and head and row.get("head") and row["head"] != head)


def first_look(a, sid: str, asked: list[dict], earlier: str, packs: dict, why: str, head: str) -> Look:
    """-> the first look SID; EARLIER: its brief text on the findings ASKED, which an earlier run of it left open. A pack that is missing or shows another
    commit than HEAD does not go to the session, and the brief says so."""
    entry, feature = entry_of_step(sid), feature_folder(a.dir, a.stage)
    row, pack = packs.get(entry), pack_path(a, entry)
    if row is None or not os.path.isfile(pack) or _is_old(row, head):
        gone = _OLD_PACK.format(pack=pack) if _is_old(row, head) else _NO_PACK
        return Look(sid, why, entry_part(a, sid) + plan_criteria.facts(feature, entry) + excused.facts(feature, entry) + gone + earlier, asked)
    return Look(sid, why, earlier, asked, pack, row["chars"] + len(earlier), frozenset(row["files"]), row["triage"][TRIAGE_CLASS] != TRIAGE_LIGHT)


def first_head(a, cfg) -> str:
    """-> what the brief of a session of first looks says they are for."""
    change = f"`git diff {audit_base(a, cfg)}...{stage_work_branch(a, cfg)}`"
    return f"prove by running code that what the backlog asked for is there. The change of the whole stage is {change}."


def first_looks(a, cfg, evs: list[dict], kinds: Sequence[tuple[str, str]], why: str) -> list[dict]:
    """-> the steps of the first looks among the first-pass audits KINDS, each (step id, agent): the packs, then the sessions; [] when none is a look. A look
    that runs again must answer the findings the one before left open."""
    sids = [sid for sid, agent in kinds if agent == EXAMINER]
    if not sids:
        return []
    filed = filed_clause(backlog_store(a.dir, os.environ), a.stage)
    now = branch_head(a, cfg)
    packing, ready = _pack_steps(a, evs, waiting(a, evs, sids, now), now)
    packs = read_packs(_stage_dir(a))
    found = [first_look(a, sid, asked, earlier, packs, why, now) for sid in sids for earlier, asked in [earlier_ask(a, evs, sid, "")]]
    return packing + steps(a, cfg, evs, found, {CLEAN, FIXES, NOT_CHECKED}, first_head(a, cfg) + filed, ready=ready)
