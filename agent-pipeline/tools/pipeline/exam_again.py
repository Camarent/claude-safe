"""The second look of an examiner, after the fix round of its entry, in two parts.

First a script step runs the proof script of each earlier blocking finding on the fixed code and writes down what it showed, with the diff of the fix round
(rerun_steps, record). Then, per entry: a finding its script still shows keeps FIXES without a model call; otherwise one examiner session reads the earlier
findings with those results, that diff and the Done lines of the fix tasks, and looks for what the fix itself broke (second_step)."""

import json
import os
import shlex

from . import fix_limit, gitx
from .audit_format import audited_sha, stage_work_branch
from .configuration import CLEAN, DONE, EV_DISPATCH, EV_RETRY, FIXES, REPORTS_DIR, SCRIPT, VERDICT_PREFIX, WORK_DIR, repo_dir, tool_cmd
from .configuration.entry_flow import (
    EXAM_AGAIN_SUFFIX,
    EXAM_DIFF_INLINE_MAX,
    EXAM_FIX_DIFF_FILE,
    EXAM_PARTLY,
    EXAM_RERUN_FILE,
    EXAM_RERUN_STEP,
    EXAMINER_MODEL_KEY,
    RERUN_FIXED,
    RERUN_NOT_RUN,
    RERUN_THERE,
    UNCHECKED_KEY,
    UNCHECKED_RAN_KEY,
)
from .configuration.event_causes import EVENT_ASKED_KEY, FIRST_FIX_PLAN
from .configuration.status_marks import ANSWER_FIXED, ANSWER_OPEN, FINDING_ID_KEY, MARK_EARLIER, MARK_EXAMINATION, MARK_VERDICT
from .configuration.verdicts import EXAMINER, NOT_CHECKED
from .exam_scripts import Shown, run, script_of
from .examiner import blocking_findings, entry_part, place_part, report_part
from .feature_entries import entries_of_text, entry_of_step, stage_entries
from .fix_cover import drops_of, round_texts
from .merged_tests import files_of
from .open_findings import ANSWERS_SHAPE, ref
from .report_marks import status_fence
from .steps_history import history
from .steps_phase import step
from .task_text import done_block
from .util import append_event, paths, read_jsonl, read_text, work_path, write_text
from .webskip import unchecked_of

TOOL = "pipeline/exam_rerun.py"


def _audit_file(a, name: str) -> str:
    return work_path(os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage), name, create=True)


def _record_file(a, entry: str) -> str:
    return _audit_file(a, EXAM_RERUN_FILE.format(entry=entry))


def _head(a, cfg) -> str:
    return gitx.try_text(os.path.abspath(repo_dir(a.dir, cfg)), "rev-parse", "--verify", "-q", stage_work_branch(a, cfg)).strip()


def read_record(a, entry: str) -> dict:
    """-> the record of the rerun for ENTRY: {"head": sha, "findings": {id: {"state", "said"}}}; empty ones when there is none."""
    return json.loads(read_text(_record_file(a, entry)) or '{"head": "", "findings": {}}')


def _first_look(a, step_id: str) -> dict[str, dict]:
    """-> {id: blocking finding} of the kept report of the first look STEP_ID."""
    return {f[FINDING_ID_KEY]: f for f in blocking_findings(read_text(_audit_file(a, f"{step_id}.md")))}


def _fix_tasks(a, evs: list[dict]) -> dict[str, tuple[str, set[str]]]:
    """-> {task id: (file text, its entry ids)} of the tasks the fix round added."""
    entries = stage_entries(a.dir, a.stage)
    texts = round_texts(os.path.join(a.dir, WORK_DIR, a.stage), evs, FIRST_FIX_PLAN)
    return {tid: (text, {e.id for e in entries_of_text(entries, text)}) for tid, text in texts.items()}


def fix_diff(a, cfg, entry: str, evs: list[dict], first: str) -> str:
    """-> the diff from the commit the first look (its report file FIRST) judged to the branch now, without the files that only fix tasks of other entries
    changed; "" when that commit is not known or nothing changed."""
    repo = os.path.abspath(repo_dir(a.dir, cfg))
    base = audited_sha(repo, first, stage_work_branch(a, cfg)) if os.path.isfile(first) else ""
    if not base:
        return ""
    span = (base, stage_work_branch(a, cfg))
    names = [n for n in gitx.try_text(repo, "diff", "--no-renames", "--name-only", "-z", *span).split("\0") if n]
    merged = files_of(a.dir, a.stage)
    mine: set[str] = set()
    others: set[str] = set()
    for tid, (_, ids) in _fix_tasks(a, evs).items():
        if ids:  # a file that a task without an entry changed as well stays with the entry whose task changed it
            (mine if entry in ids else others).update(merged.get(tid) or ())
    kept = [n for n in names if n not in others or n in mine]
    return gitx.try_text(repo, "diff", "--no-renames", *span, "--", *(f":(literal){n}" for n in kept)) if kept else ""


def record(a, cfg, step_id: str, evs: list[dict]) -> dict[str, Shown]:
    """Run the script of each blocking finding of the first look STEP_ID on the branch as it is, and write the record and the fix diff of its entry.
    -> {finding id: what its script showed}."""
    entry, stage_dir = entry_of_step(step_id), os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage)
    shown = {name: run(script_of(stage_dir, entry, name), a.dir, stage_dir) for name in _first_look(a, step_id)}
    rows = {name: {"state": s.state, "said": s.said} for name, s in shown.items()}
    write_text(_audit_file(a, EXAM_FIX_DIFF_FILE.format(entry=entry)), fix_diff(a, cfg, entry, evs, _audit_file(a, f"{step_id}.md")))
    write_text(_record_file(a, entry), json.dumps({"head": _head(a, cfg), "findings": rows}, indent=2, ensure_ascii=False) + "\n")
    return shown


def rerun_steps(a, cfg, evs: list[dict], looks: list[str]) -> list[dict]:
    """-> the script step before the second looks of the first looks LOOKS, [] when there is none. When the branch moved after its run (the lead fixed
    something and asked for a second look again), a retry event makes it run once more."""
    if not looks:
        return []
    sid = EXAM_RERUN_STEP + EXAM_AGAIN_SUFFIX
    due = [k for k in looks if not history(evs, k + EXAM_AGAIN_SUFFIX)]
    if history(evs, sid) and any(read_record(a, entry_of_step(k))["head"] != _head(a, cfg) for k in due):
        event = {"ev": EV_RETRY, "task": sid, "note": "the branch moved after the scripts ran: run them on the current head"}
        append_event(paths(a)[1], event)
        evs.append(event)
    command = f"{tool_cmd(TOOL)} rerun --dir {shlex.quote(os.path.abspath(a.dir))} --stage {shlex.quote(a.stage)} {' '.join(looks)}"
    return [step(sid, SCRIPT, None, command, {DONE}, None, "after the fixes: the examiners' own scripts run again, by script")]


def second_step(a, cfg, evs: list[dict], k: str, asked: list[dict], why: str) -> dict:
    """-> the second look after first look K: a script that says FIXES when a script still shows one of the findings ASKED that the fix plan did not drop as
    wrong, else the examiner session. FIXES there goes to the lead, never into a second fix round."""
    sid, ok, drops = k + EXAM_AGAIN_SUFFIX, {CLEAN, NOT_CHECKED}, drops_of(evs, FIRST_FIX_PLAN, asked)
    shown = read_record(a, entry_of_step(k))["findings"]
    if any(shown.get(row["id"], {}).get("state") == RERUN_THERE and ref(row) not in drops for row in asked):
        report = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage, REPORTS_DIR, "report-{rid}.md")
        command = f"{tool_cmd(TOOL)} verdict --dir {shlex.quote(os.path.abspath(a.dir))} --stage {shlex.quote(a.stage)} --report {shlex.quote(report)} {k}"
        found = {**step(sid, SCRIPT, None, command, ok, None, "a script still shows an earlier finding: FIXES without a model call"), "role": EXAMINER}
    else:
        found = step(sid, EXAMINER, cfg.get(EXAMINER_MODEL_KEY), prompt(a, cfg, evs, k, asked, drops), ok, None, why)
    return {**found, EVENT_ASKED_KEY: asked}


def _findings_part(a, k: str, asked: list[dict], drops: dict[str, str]) -> str:
    shown, full = read_record(a, entry_of_step(k))["findings"], _first_look(a, k)

    def line(row: dict) -> str:
        said = shown.get(row["id"], {"state": RERUN_NOT_RUN, "said": "no record of a run"})
        text = f"- `{row['id']}` ({row['severity']}): {full.get(row['id'], row)['text']}\n  its script on the fixed code: {said['state']} ({said['said']})"
        return text + (f"\n  the fix plan left it out as wrong: {drops[ref(row)]}" if ref(row) in drops else "")

    return (
        " The findings of the first look:\n" + "\n".join(map(line, asked)) + f"\nAnswer each in the JSON object: {ANSWERS_SHAPE} One whose script says "
        f"`{RERUN_FIXED}` is answered `{ANSWER_FIXED}`: do not run it again. Run the case of any other one yourself.\n"
    )


def _diff_part(a, entry: str) -> str:
    path = _audit_file(a, EXAM_FIX_DIFF_FILE.format(entry=entry))
    text = read_text(path)
    if not text.strip():
        return " The diff of the fix round could not be made: read the newest commits of the branch with git.\n"
    if len(text) > EXAM_DIFF_INLINE_MAX:
        return f" What the fix round changed for this entry is in the file {path} ({len(text)} characters): read it.\n"
    return f" What the fix round changed for this entry:\n```diff\n{text}\n```\n"


def _tasks_part(a, entry: str, evs: list[dict]) -> str:
    """-> the Done lines of the fix tasks of ENTRY, and the limits they add without a test on the data of the finding."""
    mine = {tid: text for tid, (text, ids) in _fix_tasks(a, evs).items() if entry in ids}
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


def prompt(a, cfg, evs: list[dict], k: str, asked: list[dict], drops: dict[str, str]) -> str:
    """-> the brief of the second look after first look K: the earlier findings ASKED with what their scripts showed, the fix diff and the fix tasks' Done
    lines. It names no diff of the whole stage: what the first look judged is settled."""
    entry = entry_of_step(k)
    return (
        f"Stage {a.stage}: second look at a backlog entry, after its fix round. The first look judged the whole entry; you judge the fix. "
        + place_part(a, cfg)
        + entry_part(a, k)
        + _findings_part(a, k, asked, drops)
        + _tasks_part(a, entry, evs)
        + _diff_part(a, entry)
        + " Your job is what the diff above brought in, and nothing outside it. For each changed function: run the case of each earlier finding in another "
        "form (another input of the same kind, another way in), and run one case where the changed code meets code that was there before. Where the fix adds a "
        "limit, a cap, a skip or a filter: run it on the data of the incident itself, the folders, files and sizes the entry and the findings name, and say "
        "whether the case of the entry still gets its result there. A fault the fix brought is new and in scope."
        + _unchecked_part(a, entry)
        + report_part(a, cfg, entry)
    )


def still_report(a, k: str, asked: list[dict], drops: dict[str, str]) -> str:
    """-> the report of the second look after first look K when a script still shows a finding of ASKED: the examination a script can take a FIXES from."""
    shown, full = read_record(a, entry_of_step(k))["findings"], _first_look(a, k)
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


def asked_of_look(a, k: str) -> tuple[list[dict], dict[str, str]]:
    """-> (the findings the newest second look after first look K was asked about, {reference: reason} of those the fix plan dropped), from the stage log."""
    evs = read_jsonl(paths(a)[1])
    asked = next((e.get(EVENT_ASKED_KEY) or [] for e in reversed(evs) if e.get("ev") == EV_DISPATCH and e.get("task") == k + EXAM_AGAIN_SUFFIX), [])
    return asked, drops_of(evs, FIRST_FIX_PLAN, asked)
