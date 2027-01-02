"""The second look of an examiner, after the fix round of its entry, in two parts.

First a script step runs the proof script of each earlier blocking finding on the fixed code and writes down what it showed, with the diff of the fix round
(rerun_steps, record); each retry of a second look runs it again. Then, per entry: a finding its script still shows keeps FIXES without a model call;
otherwise an examiner session reads the earlier findings with those results, that diff and the Done lines of the fix tasks, and looks for what the fix
itself broke (second_steps). Several such looks share sessions (exam_looks)."""

import glob
import json
import os
import shlex
import time
from collections.abc import Sequence
from dataclasses import dataclass

from . import exam_looks, fix_limit, gate_hide, gitx
from .audit_fix_plan import earlier_ask
from .audit_format import audited_sha, header_sha, stage_work_branch
from .configuration import CLEAN, DONE, EV_DISPATCH, EV_RETRY, FIXES, REPORTS_DIR, SCRIPT, VERDICT_PREFIX, WORK_DIR, repo_dir, tool_cmd
from .configuration.entry_flow import (
    EXAM_AGAIN_SUFFIX,
    EXAM_DIFF_INLINE_MAX,
    EXAM_FIX_DIFF_FILE,
    EXAM_LAST_SUFFIX,
    EXAM_LATER_SUFFIXES,
    EXAM_LEFT_OUT_MAX,
    EXAM_PARTLY,
    EXAM_RERUN_FILE,
    EXAM_RERUN_MARGIN_S,
    EXAM_RERUN_STEP,
    EXAM_STILL_WAY_OUT,
    RERUN_FIXED,
    RERUN_NOT_RUN,
    RERUN_THERE,
    UNCHECKED_KEY,
    UNCHECKED_RAN_KEY,
)
from .configuration.event_causes import EVENT_ASKED_KEY, FIRST_FIX_PLAN
from .configuration.exam_fixes import EXAM_LAST_PLAN, EXAM_RERUN_TOOL
from .configuration.status_marks import ANSWER_FIXED, ANSWER_OPEN, FINDING_ID_KEY, MARK_EARLIER, MARK_EXAMINATION, MARK_VERDICT
from .configuration.verdicts import EXAMINER, NOT_CHECKED
from .exam_looks import Look
from .exam_scripts import Shown, run_again, sandbox_note, scripts_folder
from .exam_tasks import files_in
from .examiner import blocking_findings, entry_part
from .feature_entries import entries_of_text, entry_of_step, stage_entries
from .fix_cover import drops_of, round_texts
from .merged_tests import files_of
from .open_findings import ANSWERS_SHAPE, ref, rows
from .report_marks import status_fence
from .steps_history import history
from .steps_phase import step
from .task_text import done_block
from .util import append_event, paths, read_jsonl, read_text, script_timeout, work_path, write_text
from .webskip import unchecked_of

TOOL = EXAM_RERUN_TOOL
_SECOND_OK = {CLEAN, NOT_CHECKED}
_HEAD = "second look at what the backlog asked for, after its fix round. The first look judged the whole entry; you judge the fix."


@dataclass(frozen=True, slots=True)
class Round:
    """A fix round of the examiners: the step of its plan, the suffix of the looks after it, and the plans whose tasks a look after it judges."""

    plan: str
    suffix: str
    plans: tuple[str, ...]

    @property
    def rerun_id(self) -> str:
        """-> the step id of its rerun of the scripts; its report always says DONE, its record says what it found."""
        return EXAM_RERUN_STEP + self.suffix


FIRST_ROUND = Round(FIRST_FIX_PLAN, EXAM_AGAIN_SUFFIX, (FIRST_FIX_PLAN,))
LAST_ROUND = Round(EXAM_LAST_PLAN, EXAM_LAST_SUFFIX, (FIRST_FIX_PLAN, EXAM_LAST_PLAN))  # the one extra round (exam_last)


def audit_file(a, name: str) -> str:
    return work_path(os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage), name, create=True)


def _record_file(a, entry: str) -> str:
    return audit_file(a, EXAM_RERUN_FILE.format(entry=entry))


def _head(a, cfg) -> str:
    return gitx.try_text(os.path.abspath(repo_dir(a.dir, cfg)), "rev-parse", "--verify", "-q", stage_work_branch(a, cfg)).strip()


def read_record(a, entry: str) -> dict:
    """-> the record of the rerun for ENTRY (EXAM_RERUN_FILE); one without a head and findings when there is none."""
    return json.loads(read_text(_record_file(a, entry)) or '{"head": "", "findings": {}}')


def shown_states(stage_dir: str) -> list[dict[str, str]]:
    """-> {finding id: state} of each rerun record in STAGE_DIR, in the order of their names. The same value after another rerun: it found nothing new."""
    records = sorted(glob.glob(work_path(glob.escape(stage_dir), EXAM_RERUN_FILE.format(entry="*"))))
    return [{name: row["state"] for name, row in json.loads(read_text(path))["findings"].items()} for path in records]


def _off_branch(a, cfg) -> str:
    """-> why no script may judge now: the repo has another commit checked out than the head of the stage branch; "" when it has that one."""
    here, head = gitx.try_text(os.path.abspath(repo_dir(a.dir, cfg)), "rev-parse", "--verify", "-q", "HEAD").strip(), _head(a, cfg)
    if head and here == head:
        return ""
    return f"the repo is at {here[:12] or 'no commit'}, not at the head of {stage_work_branch(a, cfg)} ({head[:12] or 'unknown'})"


def looked(a, step_id: str) -> dict[str, dict]:
    """-> {id: blocking finding} of the looks at the entry of first look STEP_ID: of its kept report, of those of the later looks, and of the record of the
    last rerun, for one that a later report only answers."""
    kept = {name: row["finding"] for name, row in read_record(a, entry_of_step(step_id))["findings"].items() if "finding" in row}
    for name in (step_id, *(step_id + suffix for suffix in EXAM_LATER_SUFFIXES)):
        kept |= {f[FINDING_ID_KEY]: f for f in blocking_findings(read_text(audit_file(a, f"{name}.md")))}
    return kept


def _fix_tasks(a, evs: list[dict], rnd: Round) -> dict[str, tuple[str, set[str]]]:
    """-> {task id: (file text, its entry ids)} of the tasks the fix rounds up to RND added."""
    entries = stage_entries(a.dir, a.stage)
    texts = {tid: text for plan in rnd.plans for tid, text in round_texts(os.path.join(a.dir, WORK_DIR, a.stage), evs, plan).items()}
    return {tid: (text, {e.id for e in entries_of_text(entries, text)}) for tid, text in texts.items()}


def _judged_file(a, step_id: str, rnd: Round) -> str:
    """-> the report file of the newest look before RND in which a session read the code of the entry of first look STEP_ID. A second look that a script
    ended names no commit: the fix before it was never read, so the look before that one counts."""
    again = audit_file(a, f"{step_id}{EXAM_AGAIN_SUFFIX}.md")
    return again if rnd is LAST_ROUND and os.path.isfile(again) and header_sha(again) else audit_file(a, f"{step_id}.md")


def _fix_range(a, cfg, entry: str, evs: list[dict], first: str, rnd: Round) -> tuple[tuple[str, ...], list[str], list[str]]:
    """-> (the commit the look before RND (its report file FIRST) judged and the branch, the files that changed between them for ENTRY, those left out as only
    fix tasks of other entries changed them); ((), [], []) when that commit is not known."""
    repo, branch = os.path.abspath(repo_dir(a.dir, cfg)), stage_work_branch(a, cfg)
    base = audited_sha(repo, first, branch) if os.path.isfile(first) else ""
    if not base:
        return (), [], []
    names = [n for n in gitx.try_text(repo, "diff", "--no-renames", "--name-only", "-z", base, branch).split("\0") if n]
    merged = files_of(a.dir, a.stage)
    mine: set[str] = set()
    others: set[str] = set()
    for tid, (_, ids) in _fix_tasks(a, evs, rnd).items():
        if ids:  # a file that a task without an entry changed as well stays with the entry whose task changed it
            (mine if entry in ids else others).update(merged.get(tid) or ())
    left_out = [n for n in names if n in others - mine]
    return (base, branch), [n for n in names if n not in left_out], left_out


def _diff(a, cfg, span: tuple[str, ...], files: list[str]) -> str:
    """-> the diff of FILES over the commits SPAN; "" without a file."""
    return gitx.try_text(os.path.abspath(repo_dir(a.dir, cfg)), "diff", "--no-renames", *span, "--", *(f":(literal){n}" for n in files)) if files else ""


def record(a, cfg, step_id: str, evs: list[dict], until: float, rnd: Round = FIRST_ROUND, by: str = "") -> dict[str, Shown]:
    """Run the script of each blocking finding of the looks at the entry of first look STEP_ID on the branch as it is, not past the moment UNTIL, and write
    the record and the fix diff of its entry after RND, as step BY ("": the rerun of RND). With another commit checked out no script runs.
    -> {finding id: what its script showed}."""
    entry, stage_dir = entry_of_step(step_id), os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage)
    findings, off = looked(a, step_id), _off_branch(a, cfg)
    shown = {name: Shown(RERUN_NOT_RUN, off) if off else run_again(stage_dir, entry, f, a.dir, until) for name, f in findings.items()}
    before = read_record(a, entry)["findings"]
    rows = {
        name: {"state": s.state, "said": s.said, "finding": {**findings[name], "text": gate_hide.masked(findings[name]["text"])}, **_since(before.get(name))}
        for name, s in shown.items()
    }
    span, files, left_out = _fix_range(a, cfg, entry, evs, _judged_file(a, step_id, rnd), rnd)
    write_text(audit_file(a, EXAM_FIX_DIFF_FILE.format(entry=entry)), _diff(a, cfg, span, files))
    found = {"head": _head(a, cfg), "by": by or rnd.rerun_id, "span": " ".join(span), "left_out": left_out, "findings": rows}
    write_text(_record_file(a, entry), json.dumps(found, indent=2, ensure_ascii=False) + "\n")
    return shown


def _since(before: dict | None) -> dict:
    """-> what the row of a finding keeps of its row BEFORE, from the last rerun (None: this is the first one)."""
    was = before["state"] if before else ""
    return {"was": was, "cleared": bool(before and before.get("cleared")) or was not in ("", RERUN_THERE)}


def rerun(a, cfg, looks: list[str], evs: list[dict], rnd: Round = FIRST_ROUND, late: str = "") -> dict[str, dict[str, Shown]]:
    """record() for each of the first looks LOOKS, all within the time limit of one script step; LATE, the step before landing, leaves out those whose scripts
    ran on this very commit. -> {first look: {finding id: what its script showed}}."""
    until = time.monotonic() + script_timeout(workspace=a.dir) - EXAM_RERUN_MARGIN_S
    due = [look for look in looks if not late or read_record(a, entry_of_step(look))["head"] != _head(a, cfg)]
    return {look: record(a, cfg, look, evs, until, rnd, late) for look in due}


def came_back(a, k: str) -> list[dict]:
    """-> the findings of first look K whose script shows the fault now and did not in an earlier rerun, as rows of open_findings. Such a fault is open, also
    when a look closed it meanwhile."""
    found = read_record(a, entry_of_step(k))["findings"]
    return rows(k, [{**row["finding"], FINDING_ID_KEY: name} for name, row in found.items() if row["state"] == RERUN_THERE and row.get("cleared")])


def undecided(a, k: str, lost: bool = False) -> list[dict]:
    """-> the findings of first look K whose script says neither that the fault is there nor that it is gone, as rows of open_findings. LOST: only those whose
    script said in the rerun before that it is gone."""
    found = read_record(a, entry_of_step(k))["findings"]
    unclear = {name: row for name, row in found.items() if row["state"] not in (RERUN_THERE, RERUN_FIXED)}
    return rows(k, [{**row["finding"], FINDING_ID_KEY: name} for name, row in unclear.items() if not lost or row.get("was") == RERUN_FIXED])


def moved(a, cfg, looks: Sequence[str]) -> bool:
    """-> True when the scripts of one of the first looks LOOKS last ran on another commit than the head of the stage branch; False when that is not known."""
    head = _head(a, cfg)
    return bool(head) and any(read_record(a, entry_of_step(k))["head"] != head for k in looks)


def _newest(evs: list[dict], ev: str, step_id: str) -> int:
    """-> the index of the newest event EV of step STEP_ID in EVS, -1 when there is none."""
    return max((i for i, e in enumerate(evs) if e.get("ev") == ev and e.get("task") == step_id), default=-1)


def _command(a, verb: str, rnd: Round, rest: str) -> str:
    """-> the command line of script step VERB (exam_rerun.py) after RND, REST being its own arguments."""
    last = " --last" if rnd is LAST_ROUND else ""
    return f"{tool_cmd(TOOL)} {verb} --dir {shlex.quote(os.path.abspath(a.dir))} --stage {shlex.quote(a.stage)}{last} {rest}"


def rerun_steps(a, cfg, evs: list[dict], looks: list[str], rnd: Round = FIRST_ROUND) -> list[dict]:
    """-> the script step before the looks that follow RND on the first looks LOOKS, [] when there is none. When the branch moved after its run, or a second
    look was asked for again (a retry), a retry event makes it run once more for the second looks that are due."""
    if not looks:
        return []
    sid = rnd.rerun_id
    due = [k for k in looks if not history(evs, k + rnd.suffix)]
    ran = _newest(evs, EV_DISPATCH, sid)
    if history(evs, sid) and any(_newest(evs, EV_RETRY, k + rnd.suffix) > ran or read_record(a, entry_of_step(k))["head"] != _head(a, cfg) for k in due):
        event = {"ev": EV_RETRY, "task": sid, "note": "a second look runs again or the branch moved: the scripts run on the current head"}
        append_event(paths(a)[1], event)
        evs.append(event)
    command = _command(a, "rerun", rnd, " ".join(due or looks))
    return [step(sid, SCRIPT, None, command, {DONE}, None, "after the fixes: the examiners' own scripts run again, by script")]


def late_step(a, sid: str, looks: list[str], why: str) -> dict:
    """-> the script step SID before landing: the scripts of the first looks LOOKS run once more on a commit they did not see."""
    return step(sid, SCRIPT, None, _command(a, "rerun", LAST_ROUND, f"--step {sid} {' '.join(looks)}"), {DONE}, None, why)


def script_look(a, k: str, asked: list[dict], rnd: Round, verb: str, why: str) -> dict:
    """-> the script step that ends the look after RND on first look K by itself: VERB (exam_rerun.py) writes its report on the findings ASKED."""
    report = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage, REPORTS_DIR, "report-{rid}.md")
    command = _command(a, verb, rnd, f"--report {shlex.quote(report)} {k}")
    return {**step(k + rnd.suffix, SCRIPT, None, command, _SECOND_OK, None, why), "role": EXAMINER, EVENT_ASKED_KEY: asked}


def _still_step(a, k: str, asked: list[dict], rnd: Round) -> dict:
    """-> the script step that ends the look after RND on first look K as FIXES: a script still shows one of the findings ASKED."""
    sid, stage_dir = k + rnd.suffix, os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage)
    return {
        **script_look(a, k, asked, rnd, "verdict", "a script still shows an earlier finding: FIXES without a model call"),
        "way_out": EXAM_STILL_WAY_OUT.format(folder=scripts_folder(stage_dir, entry_of_step(k)), step=sid),
    }


def states(a, entry: str) -> dict[str, str]:
    """-> {finding id: what the last rerun of its script says} for ENTRY."""
    return {name: row["state"] for name, row in read_record(a, entry)["findings"].items()}


def second_steps(a, cfg, evs: list[dict], looks: Sequence[tuple[str, list[dict]]], why: str, rnd: Round = FIRST_ROUND) -> list[dict]:
    """-> the steps of the looks that follow RND on the first looks LOOKS, each (step id, the findings it must answer): a script that says FIXES when a script
    still shows one the fix plan did not drop as wrong, and the sessions for the others. What a FIXES there leads to is for exam_last to say."""
    found: list[dict] = []
    judged: list[Look] = []
    for k, asked in looks:
        entry, drops = entry_of_step(k), drops_of(evs, rnd.plan, asked)
        shown = states(a, entry)
        if any(shown.get(row["id"]) == RERUN_THERE and ref(row) not in drops for row in asked):
            found.append(_still_step(a, k, asked, rnd))
        else:
            diff, text = read_text(audit_file(a, EXAM_FIX_DIFF_FILE.format(entry=entry))), prompt(a, evs, k, asked, drops, rnd)
            size = len(text) + (len(diff) if len(diff) > EXAM_DIFF_INLINE_MAX else 0)  # a long diff stands in a file the session reads
            judged.append(Look(k + rnd.suffix, why, text, asked, chars=size, files=frozenset(files_in(diff))))
    return found + exam_looks.steps(a, cfg, evs, judged, _SECOND_OK, _HEAD, rnd.suffix)


def _findings_part(a, k: str, asked: list[dict], drops: dict[str, str]) -> str:
    shown, full = read_record(a, entry_of_step(k))["findings"], looked(a, k)

    def line(row: dict) -> str:
        said = shown.get(row["id"], {"state": RERUN_NOT_RUN, "said": "no record of a run"})
        text = f"- `{row['id']}` ({row['severity']}): {full.get(row['id'], row)['text']}\n  its script on the fixed code: {said['state']} ({said['said']})"
        return text + (f"\n  the fix plan left it out as wrong: {drops[ref(row)]}" if ref(row) in drops else "")

    return (
        " The earlier findings:\n"
        + "\n".join([*map(line, asked), *filter(None, [sandbox_note()])])
        + f"\nAnswer each in the JSON object: {ANSWERS_SHAPE} One whose script says "
        f"`{RERUN_FIXED}` is answered `{ANSWER_FIXED}`: do not run it again. Run the case of any other one yourself. A new finding gets a new id.\n"
    )


def _diff_part(a, entry: str) -> str:
    path = audit_file(a, EXAM_FIX_DIFF_FILE.format(entry=entry))
    text = read_text(path)
    found = read_record(a, entry)
    names = found.get("left_out", [])
    more = f" and {len(names) - EXAM_LEFT_OUT_MAX} more" if len(names) > EXAM_LEFT_OUT_MAX else ""
    left = (
        f" The diff leaves out what only the fix tasks of other entries changed: {', '.join(names[:EXAM_LEFT_OUT_MAX])}{more}. A commit by hand in one of them "
        f"is not shown either: look with `git diff {found['span']} -- <file>` when it touches this entry.\n"
        if names
        else ""
    )
    if not text.strip():
        return left or " The diff of the fix round could not be made: read the newest commits of the branch with git.\n"
    if len(text) > EXAM_DIFF_INLINE_MAX:
        return f" What the fix round changed for this entry is in the file {path} ({len(text)} characters): read it.\n" + left
    return f" What the fix round changed for this entry:\n```diff\n{text}\n```\n" + left


def _tasks_part(a, entry: str, evs: list[dict], rnd: Round) -> str:
    """-> the Done lines of the fix tasks of ENTRY, and the limits they add without a test on the data of the finding."""
    mine = {tid: text for tid, (text, ids) in _fix_tasks(a, evs, rnd).items() if entry in ids}
    if not mine:
        return ""
    lines = [f"- {tid}: {' '.join(' '.join(done_block(text)).split())}" for tid, text in mine.items()]
    lines += [f"- seen by a script: {p}" for p in fix_limit.stage_problems(os.path.join(a.dir, WORK_DIR, a.stage)) if p.split()[1] in mine]
    return " What the fix tasks had to make true:\n" + "\n".join(lines) + "\n"


def _unchecked_part(a, entry: str) -> str:
    """-> the brief text on the scenarios the first look could not run."""
    items = unchecked_of(a.dir, a.stage, entry)
    listed = "; ".join(f"({i}) {text}" for i, text in enumerate(items, 1))
    return (
        f" The first look could not check these: {listed}. Try each again. Copy the text of one that ran now, word for word, into the list "
        f'"{UNCHECKED_RAN_KEY}" of "{MARK_EXAMINATION}"; a script keeps the others as not checked.'
        if items
        else ""
    )


def looks_again(a, cfg, evs: list[dict], looks: Sequence[str], rnd: Round = FIRST_ROUND) -> list[dict]:
    """-> the steps of the looks that follow RND on the first looks LOOKS, each with the findings it must answer."""
    asked = [(k, earlier_ask(a, evs, k, rnd.suffix)[1]) for k in looks]
    return second_steps(a, cfg, evs, asked, "asked for fixes: runs once more after they landed", rnd)


def prompt(a, evs: list[dict], k: str, asked: list[dict], drops: dict[str, str], rnd: Round = FIRST_ROUND) -> str:
    """-> the part of a brief on the look after RND on first look K: the earlier findings ASKED with what their scripts showed, the fix diff and the
    fix tasks' Done lines. It names no diff of the whole stage: what the first look judged is settled."""
    entry = entry_of_step(k)
    return (
        entry_part(a, k)
        + _findings_part(a, k, asked, drops)
        + _tasks_part(a, entry, evs, rnd)
        + _diff_part(a, entry)
        + " Your job is what the diff above brought in, and nothing outside it. For each changed function: run the case of each earlier finding in another "
        "form (another input of the same kind, another way in), and run one case where the changed code meets code that was there before. Where the fix adds a "
        "limit, a cap, a skip or a filter: run it on the data of the incident itself, the folders, files and sizes the entry and the findings name, and say "
        "whether the case of the entry still gets its result there. A fault the fix brought is new and in scope." + _unchecked_part(a, entry) + "\n"
    )


def still_report(a, k: str, asked: list[dict], drops: dict[str, str]) -> str:
    """-> the report of the second look after first look K when a script still shows a finding of ASKED: the examination a script can take a FIXES from."""
    shown, full = read_record(a, entry_of_step(k))["findings"], looked(a, k)
    there = [row for row in asked if shown.get(row["id"], {}).get("state") == RERUN_THERE and ref(row) not in drops]
    answers = [
        {FINDING_ID_KEY: row["id"], "answer": ANSWER_FIXED if shown.get(row["id"], {}).get("state") == RERUN_FIXED else ANSWER_OPEN, "reason": said["said"]}
        for row in asked
        if (said := shown.get(row["id"], {"said": "no record of a run"}))
    ]
    exam = {"status": EXAM_PARTLY, UNCHECKED_KEY: [], "findings": [full[row["id"]] for row in there if row["id"] in full]}
    lines = "\n".join(f"- {row['id']} {RERUN_THERE}: {shown[row['id']]['said']}" for row in there)
    return f"{VERDICT_PREFIX}{FIXES}\n# {EXAMINER}, by script: no model call\n{lines}\n\n" + status_fence(
        {MARK_VERDICT: FIXES, MARK_EXAMINATION: exam, MARK_EARLIER: answers}
    )


def asked_of_look(a, k: str, rnd: Round = FIRST_ROUND) -> tuple[list[dict], dict[str, str]]:
    """-> (the findings the newest look after RND on first look K was asked about, {reference: reason} of those the fix plan dropped), from the stage log."""
    evs = read_jsonl(paths(a)[1])
    asked = next((e.get(EVENT_ASKED_KEY) or [] for e in reversed(evs) if e.get("ev") == EV_DISPATCH and e.get("task") == k + rnd.suffix), [])
    return asked, drops_of(evs, rnd.plan, asked)
