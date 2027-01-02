"""The rounds of a task's review: what the round before left open, the change since the commit it saw, and the count of findings that come late.

A later round answers the earlier findings by id (open_findings.review_fault) and reads the change since the last review. It reads the whole diff again
when that change holds other work too (the branch was rebased or took in the stage branch), and when the architect corrected the task file since: the old
review judged the code against another text. The findings are still asked then, because most are faults of the code; the reviewer drops what only the old
text supports. So it does when the last review names parts it did not check (`unchecked`), and when the change cannot be read."""

import os
import re
import subprocess
from dataclasses import dataclass, field, replace
from typing import Any

from . import worktree_base, worktree_marks
from .configuration import ARCHITECT, DONE, EV_DISPATCH, EV_REPORT, EV_RETRY, FAIL, JOB_DIFF_MAX_CHARS, PASS, REVIEWER, ConfigError, work_branch
from .configuration.event_causes import EVENT_ASKED_KEY, EVENT_LATE_KEY, EVENT_SINCE_KEY
from .configuration.status_marks import ANSWER_FIXED, ANSWER_OPEN, ANSWER_WRONG, FINDING_ID_KEY, FINDINGS_KEY
from .configuration.step_texts import UNANSWERED_REASON
from .open_findings import ANSWERS_SHAPE, SAME_COMMIT_KEY, answers, listed, listing, rows, still_open
from .util import read_text
from .verdicts import unchecked_of
from .worktrees import git_text, job_heads

REVIEW_ROWS = "review"  # the `audit` word of the rows a review leaves open
HUNK_RE = re.compile(r"(?m)^@@ -\S+ \+(\d+)(?:,(\d+))? @@")  # the new side of a hunk: first line, number of lines (1 when left out)


@dataclass(frozen=True, slots=True)
class RepoChange:
    """The commits of one repo of the job that the last review has not seen: OLD (it saw that one) to NEW, in the worktree ROOT; REL is its folder in the
    project, "" for the project itself; DIFF is their text."""

    rel: str
    root: str
    old: str
    new: str
    diff: str


@dataclass(frozen=True, slots=True)
class Before:
    """What the reviews of a task so far leave to the next one: the open findings (open_findings rows), the last report, the job heads it saw and the
    change since ([] when there is no clean one). REPLANNED: the architect corrected the task file after that report.
    UNCHECKED: the parts that review names as not checked. JUDGED: {finding id: the job heads of the last review that reported the finding}."""

    asked: list[dict] = field(default_factory=list)
    report: str = ""
    heads: str = ""
    changes: list[RepoChange] = field(default_factory=list)
    replanned: bool = False
    unchecked: list[str] = field(default_factory=list)
    judged: dict[str, str] = field(default_factory=dict)


def _heads(text: str) -> dict[str, str]:
    """-> {repo folder: sha} of a worktrees.job_heads TEXT."""
    return {rel: sha for rel, _, sha in (part.partition("=") for part in text.split(";")) if sha}


def _restarts(event: dict) -> bool:
    """-> True for a lead's plain retry: the task starts over, and its old reviews judge work that is gone."""
    return event["ev"] == EV_RETRY and not event.get("from") and not event.get("auto")


def _marked(found: Before, heads: str) -> list[dict]:
    """-> the open findings of FOUND, each that a review reported on the very commit HEADS with SAME_COMMIT_KEY: nothing can have fixed it since."""
    return [{**row, SAME_COMMIT_KEY: True} if heads and found.judged.get(row["id"]) == heads else row for row in found.asked]


def _after(found: Before, report: dict, head: str) -> Before:
    """-> what is left after reviewer REPORT, which saw HEAD, when FOUND was left before it."""
    if report["verdict"] == PASS:
        return Before()
    body = read_text(report.get("file") or "")
    own, unchecked = rows(REVIEW_ROWS, listed(body)), unchecked_of(body)
    if not own and not unchecked and not answers(body):  # the session ended with no review
        return found
    heads = head or found.heads  # the rerun after an ESCALATE logs no head: it saw the same commit
    ids = {row["id"] for row in own}
    open_ids = {row["id"] for row in still_open(body, _marked(found, heads))} - ids
    left = [row for row in found.asked if row["id"] in open_ids]
    judged = {**{name: found.judged.get(name, "") for name in open_ids}, **dict.fromkeys(ids, heads)}
    return Before([*own, *left], report["file"], heads, unchecked=unchecked, judged=judged)


def _last_review(evs: list[dict], tid: str) -> Before:
    """-> the open findings, the report and the heads the reviews of task TID leave in the stage log EVS; the log and not the task's history, because a retry
    from the review takes the reviews out of that."""
    heads: dict[str, str] = {}
    found = Before()
    for e in (e for e in evs if e.get("task") == tid):
        if e["ev"] == EV_DISPATCH:
            heads[e["id"]] = e.get("head") or ""
        elif e["ev"] == EV_REPORT and e.get("role") == REVIEWER:
            found = _after(found, e, heads.get(e["id"], ""))
        elif e["ev"] == EV_REPORT and e.get("role") == ARCHITECT and e["verdict"] == DONE:
            found = replace(found, replanned=True)
        elif _restarts(e):
            found = Before()
    return found


def _changes(a: Any, tid: str, heads: str) -> list[RepoChange]:
    """-> _read_changes, [] when git runs out of time."""
    try:
        return _read_changes(a, tid, heads)
    except subprocess.TimeoutExpired:
        return []


def _read_changes(a: Any, tid: str, heads: str) -> list[RepoChange]:
    """-> what each repo of task TID holds beyond HEADS; [] when nothing changed, when one of them was rebased, took in other
    work or is new, and when git does not give the diff."""
    saw = _heads(heads)
    if not saw:
        return []
    try:
        cfg, _branch, parts = worktree_marks.task_parts(getattr(a, "dir", "."), a.stage, tid)
    except (RuntimeError, OSError, ConfigError):
        return []
    found = []
    for rel, repo, root in parts:
        old, new = saw.get(rel, ""), git_text(root, "rev-parse", "HEAD").strip()
        base = worktree_base.base_branch(repo, work_branch(cfg, a.stage))
        forks = [git_text(root, "merge-base", base, sha).strip() for sha in (old, new)] if old and new else []
        if not forks or not forks[0] or forks[0] != forks[1] or git_text(root, "merge-base", old, new).strip() != old:
            return []
        if old != new:
            diff = git_text(root, "diff", old, new)
            if not diff:  # git failed, or the commits undo each other: a brief with an empty change would hide that
                return []
            found.append(RepoChange(rel, root, old, new, diff))
    return found


def before(a: Any, tid: str) -> Before | None:
    """-> what the reviews of task TID so far leave to the next one; None for a first review, and when they leave neither a finding nor an
    unchecked part."""
    last = _last_review(getattr(a, "orch_events", None) or [], tid)
    if not last.asked and not last.unchecked:
        return None
    whole = last.replanned or last.unchecked
    return replace(last, asked=_marked(last, job_heads(a, tid)), changes=[] if whole else _changes(a, tid, last.heads))


def dispatch_fields(a: Any, tid: str) -> dict:
    """-> the dispatch event fields of the next review of task TID: the findings it must answer and, when it reads a change only, the heads that starts from."""
    last = before(a, tid)
    if last is None:
        return {}
    return {**({EVENT_ASKED_KEY: last.asked} if last.asked else {}), **({EVENT_SINCE_KEY: last.heads} if last.changes else {})}


def asked_note(last: Before | None) -> str:
    """-> the reviewer brief text with the findings of the round before; "" for a first review."""
    if last is None:
        return ""
    scope = (
        "Then review only the change since that review, which stands below; the rest of the diff was judged there."
        if last.changes
        else "The task file was corrected since that review, so judge each finding and the whole diff by the task text as it is now."
        if last.replanned
        else "That review did not check all of the work, so review the whole diff too."
        if last.unchecked
        else "There is no clean change since that review (the same commit is judged again, or the branch took in other work), so review the whole diff too."
    )
    same = ", ".join(row["id"] for row in last.asked if row.get(SAME_COMMIT_KEY))
    moot = f" No commit came after the review that reported {same}: the answer is `{ANSWER_OPEN}` or `{ANSWER_WRONG}`, never `{ANSWER_FIXED}`." if same else ""
    findings = (
        f" It left these findings:\n{listing(last.asked, full=False)}\nAnswer each of them in the JSON object first: {ANSWERS_SHAPE} One that is "
        f'`{ANSWER_OPEN}` also stays in "{FINDINGS_KEY}", with its "{FINDING_ID_KEY}". A new finding gets a new id.{moot}'
        if last.asked
        else ""
    )
    unchecked = f" It did not check these parts, so check them now: {'; '.join(last.unchecked)}." if last.unchecked else ""
    return f"\nThis is a later review round. The review before it is {last.report}.{findings}{unchecked} {scope}\n"


def change_note(last: Before | None) -> str:
    """-> the reviewer brief text with the change since the last review, cut per repo; "" when the whole diff is to be read."""
    texts = []
    for change in last.changes if last else ():
        args = ("diff", "-p", change.old, change.new)
        body = change.diff
        cut = f"\n[... cut at {JOB_DIFF_MAX_CHARS} characters]" if len(body) > JOB_DIFF_MAX_CHARS else ""
        texts.append(f"=== repo {change.rel or '.'}: `git -C {change.root} {' '.join(args)}` ===\n{body[:JOB_DIFF_MAX_CHARS]}{cut}")
    return ". The change since the last review:\n" + "\n\n".join(texts) + "\n" if texts else ""


def _is_late(item: dict, changes: list[RepoChange]) -> bool:
    """-> True when finding ITEM names a place that CHANGES do not touch; a hunk counts with its context lines."""
    path = item["file"]
    for change in changes:  # the nested repos come first, the project itself last
        inside = os.path.relpath(path, change.root) if os.path.isabs(path) else os.path.relpath(path, change.rel or ".")
        if not inside.startswith(".."):
            hunks = HUNK_RE.findall(git_text(change.root, "--literal-pathspecs", "diff", change.old, change.new, "--", inside))
            return not any(item["line"] < 1 or int(first) <= item["line"] < int(first) + int(count or 1) for first, count in hunks)
    return True


def answered(d: dict, body: str, taken: tuple[str, str, dict]) -> tuple[str, str, dict]:
    """-> TAKEN (verdict, reason, report event fields) of the report BODY of dispatch D; a reviewer PASS that leaves a finding of EVENT_ASKED_KEY open is
    unclear, so the auto retry runs. `cs-report write` refuses such a report, but a reply can become the report without it."""
    if d["role"] == REVIEWER and taken[0] == PASS and still_open(body, d.get(EVENT_ASKED_KEY) or []):
        return FAIL, UNANSWERED_REASON, taken[2]
    return taken


def late_field(a: Any, dispatch: dict, body: str) -> dict:
    """-> the report event field of a review that read a change only (report BODY of DISPATCH): how many of its new blocking findings are in code that did not
    change since the review before, so that review could have had them. {} for any other report, and when the change cannot be read any more."""
    changes = _changes(a, dispatch["task"], dispatch.get(EVENT_SINCE_KEY) or "")
    if not changes:
        return {}
    asked = {row["id"] for row in dispatch.get(EVENT_ASKED_KEY) or []}
    new = [item for item in listed(body) if item.get(FINDING_ID_KEY) not in asked and item["file"]]
    try:
        return {EVENT_LATE_KEY: sum(_is_late(item, changes) for item in new)}
    except subprocess.TimeoutExpired:
        return {}
