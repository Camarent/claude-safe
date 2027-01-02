"""The fixer as the last resort for project code: which escalations the block of an ask has, which of them ran, and whether a fixer session may start.

A block about the pipeline goes to the fixer at once. One about the project's code goes there once, and only when every escalation that exists for
that kind of block was dispatched and took a turn; otherwise the lead is asked. The driver sends a task back to a rung of the dev ladder that was
skipped or empty before it stops (dev_rungs). A session that took no turn is no rung (took_turn). "Once" counts per task or entry (_subject), whatever
its work does after that session."""

import os
import re
from collections.abc import Iterable, Sequence
from typing import NamedTuple

from . import fixer_metrics, gate_hide
from .ask_cause import cause_of
from .classify import STOP, classify_test_run, nothing_selected
from .configuration import (
    AGENT_RETRY_KEY,
    BLOCKED_FILE,
    CAUSE_TEST_RUN,
    DEV,
    ENV_FIXER_CHILD,
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    FAIL,
    FIXER_FALLBACK_ASK,
    FIXER_KEY,
    FIXER_MAX_RUNS_KEY,
    FIXER_RETRY_NOTE_PREFIX,
    KIND_FIX_PLAN,
    MANUAL_RETRY_KEY,
    ORCH_LOG,
    SCRIPT,
    STEP_OK,
    WORK_DIR,
    project,
)
from .configuration.ask_causes import (
    ASK_DECISION,
    ASK_PIPELINE,
    ASK_SAID,
    ASK_SILENT,
    CASE_LAST_RESORT,
    CASE_PIPELINE,
    CHECK_ROUNDS,
    DEV_LADDER,
    FIXER_REASON_CAUSE,
    LAST_RESORT_ASK,
    LAST_RESORT_BRIEF,
    MERGE_KEY_RE,
    NO_REPORT_FILE,
    NO_ROUND_STEPS,
    NUMBERED_STEPS,
    PR_READY_ROUNDS,
    RUNG_MERGER,
    RUNG_NEVER,
    RUNG_UNKNOWN,
    SIZE_ASK_LINE,
    STATE_DECISION,
    STATE_LINE,
    STATE_MISSING,
    STATE_USED,
)
from .configuration.entry_flow import EXAM_LAST_SUFFIX, EXAMINER_STEP_PREFIX
from .configuration.event_causes import EVENT_ASKED_KEY, EVENT_OPEN_KEY, FIRST_FIX_PLAN, KIND_AUDIT, RED_CHECK_NAMES
from .configuration.exam_fixes import EXAM_LAST_PLAN
from .configuration.flags import TEST_LINES_STEP
from .configuration.merge_steps import FIX_GATE_KEY_STEP_PREFIX, MERGE_FIX_STEP_PREFIX, MERGE_FIX_TASK_RE, MERGE_KEY_STEP_PREFIX
from .configuration.red_brief import RED_STOP_NAME
from .event_cause import cause, script_ids
from .feature_entries import entry_of_step
from .fix_cover import answered_by, round_texts
from .fix_round import round_tasks, since_lead_reset
from .graph_problems import LIMIT_ASK
from .open_findings import ref
from .plan_files import task_paths
from .rungs import sessions_ran
from .task_text import task_ids
from .util import read_jsonl, read_text, work_path


class Rung(NamedTuple):
    """One escalation of a block: its name (a model on the dev ladder, a step id, or what it is), whether it took a turn, and what its work ended in."""

    name: str
    ran: bool
    said: str


class Case(NamedTuple):
    """Why a fixer session may start on an ask (CASE_PIPELINE, CASE_LAST_RESORT), or "" with the line for the lead. MISSING: a rung never took a
    turn, so nobody has to decide anything yet. RESTART: a new start of the run is an answer (a plan far over `max_tasks`)."""

    case: str
    rungs: tuple[Rung, ...] = ()
    line: str = ""
    missing: bool = False
    stop: str = ""  # what the stop of the driver after a red check says: what failed, and what each rung tried (steps_red.stop)
    restart: bool = False

    def tried(self) -> str:
        """-> the text on what was tried: that of the stop, else a line from the rungs."""
        return f"\n{self.stop.strip()}\n" if self.stop.strip() else "; ".join(f"{r.name}: {r.said}" for r in self.rungs) or RUNG_NEVER


class Picked(NamedTuple):
    """The asks of the next fixer session, all of one case, and the reason of each ask that gets none."""

    asks: list[str]
    reasons: dict[str, str]
    case: str
    cases: dict[str, Case]

    def fields(self) -> dict:
        """-> what the metrics row of the session records about its case."""
        rungs = {ask: [r.name for r in self.cases[ask].rungs] for ask in self.asks}
        return {"case": self.case, **({"rungs": rungs} if self.case == CASE_LAST_RESORT else {})}

    def brief(self) -> str:
        """-> the text a last-resort session gets: what each rung tried and how it ended. "" for a fault of the pipeline."""
        if self.case != CASE_LAST_RESORT:
            return ""
        return gate_hide.masked(LAST_RESORT_BRIEF.format(asks=" ".join(LAST_RESORT_ASK.format(ask=ask, rungs=self.cases[ask].tried()) for ask in self.asks)))

    def lands_anyway(self) -> bool:
        """-> True when a failed session does not stop the run: an entry that is not met lands with the rest (exam_last)."""
        return self.case == CASE_LAST_RESORT and all(ask.startswith(EXAMINER_STEP_PREFIX) and ask.endswith(EXAM_LAST_SUFFIX) for ask in self.asks)


def _is_lead_reset(e: dict) -> bool:
    """-> True for a retry the lead wrote that starts the step over: not an automatic one, nor one of the fixer, its hook or a later step."""
    by_hook = str(e.get("note") or "").startswith(FIXER_RETRY_NOTE_PREFIX)
    return e.get("ev") == EV_RETRY and bool(e.get(MANUAL_RETRY_KEY)) and not (e.get(AGENT_RETRY_KEY) or e.get("from") or by_hook)


def retry_times(folder: str) -> dict[str, float]:
    """The newest lead retry of each ask in the orch log of FOLDER: ask id -> the event time t (epoch seconds). {} when the log has none.
    A retry written by the fixer hook or by an agent session (AGENT_RETRY_KEY) is no lead retry: it never resets the run cap."""
    times: dict[str, float] = {}
    for ev in read_jsonl(os.path.join(folder, ORCH_LOG)):
        if (
            ev.get("ev") == EV_RETRY
            and ev.get("t") is not None
            and not str(ev.get("note") or "").startswith(FIXER_RETRY_NOTE_PREFIX)
            and not ev.get(AGENT_RETRY_KEY)
        ):
            times[ev["task"]] = max(times.get(ev["task"], 0.0), ev["t"])
    return times


def since_reset(evs: list[dict], ask: str) -> list[dict]:
    """-> the events of EVS after the lead's last reset of ASK."""
    return evs[max((i for i, e in enumerate(evs) if e.get("task") == ask and _is_lead_reset(e)), default=-1) + 1 :]


def runs_since(runs: Iterable[dict], ask: str, since: float | None) -> list[dict]:
    """-> the fixer runs of RUNS on ASK that ended after the moment SINCE (None: all): those that count toward its run cap."""
    return [r for r in runs if ask in r.get("ask_ids", ()) and (since is None or r["end"] >= since)]


def took_turn(folder: str, evs: list[dict]) -> set[str]:
    """-> the ids of the dispatches in EVS whose session ran (rungs.sessions_ran). A failed run of a second provider alone does not count: its step runs again
    on the model of the rung, and that session decides."""
    return {rung.step for rung in sessions_ran(folder, [e for e in evs if e.get("ev") == EV_DISPATCH], evs) if not rung.failed}


def _sent(evs: list[dict], pattern: str) -> list[dict]:
    """-> the dispatches of the steps whose whole id matches PATTERN."""
    return [e for e in evs if e.get("ev") == EV_DISPATCH and re.fullmatch(pattern, str(e.get("task")))]


def devs_of(evs: list[dict], task: str) -> list[dict]:
    return [e for e in _sent(evs, re.escape(task)) if e.get("role") == DEV]


def _result(evs: list[dict], sent: list[dict]) -> str:
    """-> how the work of the last dispatch of SENT ended: the first report of its step that did not pass, before the next dev run; else the last one."""
    if not sent:
        return RUNG_NEVER
    last = sent[-1]
    after = [e for e in evs[evs.index(last) + 1 :] if e.get("task") == last.get("task")]
    end = next((i for i, e in enumerate(after) if e.get("ev") == EV_DISPATCH and e.get("role") == DEV), len(after))
    reports = [e for e in after[:end] if e.get("ev") == EV_REPORT]
    found = next((e for e in reports if e.get("verdict") not in STEP_OK), reports[-1] if reports else None)
    return f"{last.get('id')}, then {found.get('verdict')} of the {found.get('role')} in {found.get('file')}" if found else f"{last.get('id')}, no report"


def _rung(name: str, evs: list[dict], sent: list[dict], done: set[str]) -> Rung:
    """-> the rung NAME, whose dispatches are SENT."""
    ran = [e for e in sent if str(e.get("id")) in done]
    return Rung(name, bool(ran), _result(evs, ran or sent))


def dev_rungs(evs: list[dict], devs: list[dict], done: set[str]) -> list[Rung]:
    """-> the rungs of the dev runs DEVS: each model that ran, and the ones of the dev ladder above it that did not; nothing goes back below a model that
    ran. A model the ladder does not know (the log of an older version) stands above it."""
    sent: dict[str, list[dict]] = {model: [] for model in DEV_LADDER}
    for e in devs:
        if e.get("model"):
            sent.setdefault(str(e["model"]), []).append(e)
    rungs = [_rung(model, evs, own, done) for model, own in sent.items()]
    ran = [i for i, r in enumerate(rungs) if r.ran]
    low = ran[-1] if ran else next((i for i, own in enumerate(sent.values()) if own), 0)
    return [r for i, r in enumerate(rungs) if r.ran or (i >= low and r.name in DEV_LADDER)]


def _answers(folder: str, evs: list[dict], step: str, look: str) -> dict[str, set[str]]:
    """-> {task of fix round STEP: the findings of audit LOOK it answers}; LOOK "": of every audit."""
    asked = [row for e in _sent(evs, re.escape(step)) for row in e.get(EVENT_ASKED_KEY) or ()]
    own = {ref(row) for row in asked if look in ("", row["audit"])}
    texts = round_texts(folder, evs, step)
    return {tid: answered_by(texts.get(tid, ""), asked) & own for tid in round_tasks(evs, step, task_ids(folder))}


def _round(folder: str, evs: list[dict], done: set[str], step: str, look: str = "", refs: set[str] | None = None) -> Rung:
    """-> fix round STEP as one rung: it ran when a dev took a turn on each of its tasks. LOOK: only its tasks for the findings of that audit. REFS: each of
    them has a task."""
    answers = _answers(folder, evs, step, look)
    devs = {tid: devs_of(evs, tid) for tid, found in answers.items() if found or not look}
    ran = bool(devs) and all(any(str(e.get("id")) in done for e in sent) for sent in devs.values())
    covered = refs is None or (bool(refs) and refs <= set().union(*(answers[tid] for tid in devs)))
    return Rung(step, ran and covered, "; ".join(f"{tid}: {_result(evs, sent)}" for tid, sent in devs.items()) or RUNG_NEVER)


def _audit_rungs(folder: str, evs: list[dict], done: set[str], ask: str, event: dict) -> list[Rung]:
    """-> the fix rounds before the look ASK of an audit; for an examiner the first one and the extra one, which has a task for each open finding."""
    look, _, number = ask.rpartition("-") if re.search(r"-\d+$", ask) else (ask, "", "2")
    if entry_of_step(ask):
        still = {ref({**row, "audit": look}) for row in event.get(EVENT_OPEN_KEY) or ()}
        return [_round(folder, evs, done, FIRST_FIX_PLAN, look), _round(folder, evs, done, EXAM_LAST_PLAN, look, still)]
    return [_round(folder, evs, done, f"{KIND_FIX_PLAN}-{n}", look) for n in range(1, int(number))]


def _merge_key(ask: str) -> str:
    """-> what the merge step ASK merges: the key of its batch, or the retried task whose rebase has the conflict."""
    if of_task := re.fullmatch(MERGE_FIX_TASK_RE, ask):
        return of_task[1]
    found = re.search(MERGE_KEY_RE, ask)
    return found[0] if found else ask


def _merge_rungs(evs: list[dict], done: set[str], ask: str) -> list[Rung]:
    """-> the repairs of a merge: the gate fix on the dev ladder when one was sent, else the merger of a conflict."""
    key = re.escape(_merge_key(ask))
    if gates := _sent(evs, rf"{FIX_GATE_KEY_STEP_PREFIX}{key}(-.+)?"):
        return dev_rungs(evs, gates, done)
    return [_rung(RUNG_MERGER, evs, _sent(evs, rf"{MERGE_FIX_STEP_PREFIX}{key}(-.+)?"), done)]


def _check_rungs(folder: str, evs: list[dict], done: set[str], ask: str) -> list[Rung]:
    """-> the fix rounds of a check of the whole stage; a check without a known one has a rung that never ran, so that the lead is asked."""
    if ask.startswith(PR_READY_ROUNDS[0]):
        steps = list(dict.fromkeys(str(e["task"]) for e in _sent(evs, rf"{PR_READY_ROUNDS[1]}\d+"))) or [PR_READY_ROUNDS[1]]
    elif ask.startswith(TEST_LINES_STEP):
        steps = [f"{KIND_FIX_PLAN}-{ask.removesuffix('-2')}"]
    else:
        steps = [plan for prefix, plan in CHECK_ROUNDS.items() if ask.startswith(prefix)]
    return [_round(folder, evs, done, step) for step in steps] or [Rung(RUNG_UNKNOWN, False, RUNG_NEVER)]


def rungs_of(folder: str, evs: list[dict], ask: str, event: dict, done: set[str]) -> list[Rung]:
    """-> every escalation that exists for the block of ASK about the project's code, EVENT its report. A step that has none (NO_ROUND_STEPS) gives []."""
    own = since_lead_reset(evs, ask)
    if devs := devs_of(own, ask):
        return dev_rungs(own, devs, done)
    mine = since_reset(evs, ask)
    if ask.startswith(NO_ROUND_STEPS):
        return []
    if ask.startswith(f"{KIND_AUDIT}-"):
        return _audit_rungs(folder, evs, done, ask, event)
    if ask.startswith((MERGE_KEY_STEP_PREFIX, FIX_GATE_KEY_STEP_PREFIX)):
        return _merge_rungs(mine, done, ask)
    return _check_rungs(folder, evs, done, ask)


def _subject(ask: str) -> str:
    """-> what ASK is about, whichever of its steps asks: the task or batch of a merge, a look or a check without the number of its run."""
    if ask.startswith((MERGE_KEY_STEP_PREFIX, FIX_GATE_KEY_STEP_PREFIX)):
        return _merge_key(ask)
    return re.sub(r"-\d+$", "", ask) if ask.startswith(NUMBERED_STEPS) else ask


def _used(folder: str, evs: list[dict], ask: str) -> bool:
    """-> True when the fixer had its one session as the last resort on the subject of ASK since the lead last reset it."""
    about = _subject(ask)
    since = max((float(e.get("t") or 0) for e in evs if _is_lead_reset(e) and _subject(str(e.get("task"))) == about), default=0.0)
    last = [r for r in fixer_metrics.read_runs(folder) if r.get("case") == CASE_LAST_RESORT and r["end"] >= since]
    return any(_subject(str(other)) == about for r in last for other in r.get("ask_ids", ()))


def no_dev_helps(folder: str, evs: list[dict], ask: str, event: dict) -> bool:
    """-> True when EVENT, the report that left the task ASK open, is a red test run that no dev can turn green: the classes for which the driver starts no
    dev either (steps._test_fail_step)."""
    sent = next((e for e in evs if e.get("ev") == EV_DISPATCH and e.get("id") == event.get("id")), {})
    text = read_text(event.get("file") or "")
    if event.get("role") != SCRIPT or event.get("verdict") != FAIL or cause(sent) != CAUSE_TEST_RUN or not text:
        return False
    root = os.path.abspath(folder).rpartition(f"{os.sep}{WORK_DIR}{os.sep}")[0]
    return classify_test_run(text, folder, ask, root)[0] in STOP or nothing_selected(text, task_paths(folder, ask))


def _size_ask(folder: str, ask: str) -> str:
    """-> what the block of FOLDER says about a plan far over `max_tasks`; "" when ASK, the ask of a block that names no step, is about something else."""
    line = next((x for x in read_text(os.path.join(folder, BLOCKED_FILE)).splitlines() if LIMIT_ASK in x), "") if ask == FIXER_FALLBACK_ASK else ""
    return line.partition(" (setting")[0].strip()


def case_of(folder: str | os.PathLike[str], ask: str) -> Case:
    """-> whether a fixer session may start on ASK in the block folder FOLDER, and as what."""
    folder = os.fspath(folder)
    size = _size_ask(folder, ask)
    return Case("", line=SIZE_ASK_LINE.format(asked=size), restart=True) if size else _case_of_step(folder, ask)


def _case_of_step(folder: str, ask: str) -> Case:
    """-> the case of ASK by its reports and its escalations."""
    evs = [e for e in read_jsonl(os.path.join(folder, ORCH_LOG)) if "ev" in e]  # a damaged row must not stop the recovery
    kind, event = cause_of(evs, ask, folder)
    if kind == ASK_DECISION:
        return Case("", line=_lead_line(ask, kind, event, STATE_DECISION))
    if _used(folder, evs, ask):  # before the class: a session after the last one is never another kind of first one
        return Case("", line=_lead_line(ask, kind, event, STATE_USED))
    if kind == ASK_PIPELINE or event is None:
        return Case(CASE_PIPELINE)
    if no_dev_helps(folder, evs, ask, event):
        return Case("", line=_lead_line(ask, kind, event, STATE_LINE))
    rungs = tuple(rungs_of(folder, evs, ask, event, took_turn(folder, evs)))
    if missing := ", ".join(r.name for r in rungs if not r.ran):
        return Case("", rungs, _lead_line(ask, kind, event, STATE_MISSING.format(rungs=missing)), missing=True)
    return Case(CASE_LAST_RESORT, rungs, stop=_stop_text(folder, evs, ask, event))


def _stop_text(folder: str, evs: list[dict], ask: str, event: dict) -> str:
    """-> what the driver wrote when a check of task ASK stayed red after the whole dev ladder; "" when EVENT, the report that left ASK open, is not the red
    run of such a check: the file is then about an older block."""
    red = event.get("verdict") == FAIL and any(event.get("id") in script_ids(evs, check) for check in RED_CHECK_NAMES)
    return read_text(work_path(folder, RED_STOP_NAME.format(task=ask))) if red else ""


def _lead_line(ask: str, kind: str, event: dict | None, state: str) -> str:
    """-> the line for the lead on ASK of the class KIND, left open by the report EVENT (None: by no report), for the reason STATE."""
    said = ASK_SAID.format(verdict=event.get("verdict"), role=event.get("role"), cause=kind) if event else ASK_SILENT
    return FIXER_REASON_CAUSE.format(ask=ask, said=said, state=state, report=(event or {}).get("file") or NO_REPORT_FILE)


def lead_cases(folder: str | os.PathLike[str], asks: Iterable[str]) -> dict[str, Case]:
    """-> {ask: its case} for each of ASKS that no fixer session may start on."""
    found = {ask: case_of(folder, ask) for ask in asks}
    return {ask: case for ask, case in found.items() if not case.case}


def lead_lines(folder: str | os.PathLike[str], asks: Iterable[str]) -> dict[str, str]:
    """-> {ask: the line for the lead} for each of ASKS that no fixer session may start on."""
    return {ask: case.line for ask, case in lead_cases(folder, asks).items()}


def pick(folder: str, asks: Sequence[str]) -> Picked:
    """-> the asks of ASKS the next fixer session takes: the faults of the pipeline first, and without one the last resorts."""
    cases = {ask: case_of(folder, ask) for ask in asks}
    case = CASE_PIPELINE if any(c.case == CASE_PIPELINE for c in cases.values()) else CASE_LAST_RESORT
    return Picked([ask for ask in asks if cases[ask].case == case], {ask: c.line for ask, c in cases.items() if not c.case}, case, cases)


def fixer_due(a, ask: str) -> bool:
    """-> True when this driver runs below the fixer hook, and the hook will give ASK its one session as the last resort: the run cap
    of the hook has one left too."""
    folder = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage)
    if not os.environ.get(ENV_FIXER_CHILD) or case_of(folder, ask).case != CASE_LAST_RESORT:
        return False
    used = runs_since(fixer_metrics.read_runs(folder), ask, retry_times(folder).get(ask))
    return len(used) < int(project(a.dir)[FIXER_KEY][FIXER_MAX_RUNS_KEY])
