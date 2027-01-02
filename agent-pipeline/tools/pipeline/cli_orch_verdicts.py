"""Report verdicts for the orchestrator: read a finished agent's report, name the verdict, say why, retry an unclear one once."""

import os
import re

from . import gitx, worktree_base, worktree_merge
from .cli_retry import WHY_MAX
from .configuration import EV_RETRY, EVENT_REASON_CODE_KEY, METRICS_LOG
from .configuration.event_causes import CODE_CHECK_ERROR
from .configuration.step_texts import NO_REPORT_MARK, NO_REPORT_REASON, NO_TURN_MARK, NO_TURN_REASON, WIP_SUBJECT
from .configuration.verdicts import DEV, RERUN_FROM, SCRIPT
from .event_cause import code_of_reason, reason_code, report_fields
from .util import append_event, append_jsonl, now
from .verdicts import ROLES, is_unclear, missing_note, verdict


def _job_commits(log, d) -> list[str]:
    """One-line commits the dev's job branch holds past its base: a dev that wrote no report may have committed work already. [] for other roles or when no job worktree is live."""
    if d["role"] != DEV:
        return []
    stage_dir = os.path.dirname(log)
    info = worktree_base.live_job(os.path.dirname(os.path.dirname(stage_dir)), os.path.basename(stage_dir), d["task"])
    if not info:
        return []
    text = gitx.try_text(info["root"], "log", "--format=%h %s", f"{info['base']}..{info['branch']}")
    return [ln for ln in text.splitlines() if ln.strip()]


def _has_content_change(root, a_dir, stage, task) -> bool:
    """True when job worktree ROOT holds a change other than a pure mode change of one of the task's Predicted paths (a content change always counts)."""
    mode_only = gitx.mode_only(root)
    predicted = worktree_merge.task_predicted(a_dir, stage, task)
    skipped = {p for p in mode_only if worktree_merge.is_predicted(p, predicted)}
    return any(ln[3:] not in skipped for ln in gitx.try_text(root, "status", "--porcelain").splitlines() if ln.strip())


def wip_commit(a_dir, stage, d) -> str:
    """WIP commit of a dev dispatch that ended with no report: every change in its live job worktree (tracked and untracked files) goes onto the job branch under the WIP subject, so a cut loses nothing. -> the subject, or "" when nothing was committed (not a dev, no live job worktree, no change beyond a predicted path's mode, or git refused)."""
    if d.get("role") != DEV:
        return ""
    info = worktree_base.live_job(a_dir, stage, d["task"])
    if not info or not _has_content_change(info["root"], a_dir, stage, d["task"]):
        return ""
    added = gitx.try_run(info["root"], "add", "-A")
    if not added or added.returncode:
        return ""
    subject = WIP_SUBJECT.format(task=d["task"])
    done = gitx.try_run(info["root"], "commit", "-q", "-m", subject)
    return subject if done and done.returncode == 0 else ""


def report_verdict(d, text, report_id=""):
    if d["role"] not in ROLES:
        return ("REPORTED", "") if text.strip() else ("MISSING", "no report file written")
    if not text.strip() or text.startswith(NO_REPORT_MARK):
        return ROLES[d["role"]][1], NO_REPORT_REASON
    if text.startswith(NO_TURN_MARK):
        return ROLES[d["role"]][1], NO_TURN_REASON
    return verdict(d["role"], text, report_id)


_WHY_LINE = re.compile(r"^(?:VERDICT:\s*)?(?:BLOCKED|ESCALATE|FAIL|PASS|DONE|OK)\b:?\s*(.*)$")
_HANDOFF_LINE = re.compile(
    r"^\W*REPORT\s+\S+\W*$|^# [\w-]+, \S+ \([0-9a-f]{7,40}\)$"
)  # the agent's last reply line `REPORT <id>` or the head line of an audit report: never a reason


def report_why(text):
    """First line that says why: verdict-line text, else the first non-verdict line; a bare verdict word when the report says no more. Skips the `REPORT <id>` handoff line. Cut to WHY_MAX chars (a block reason names the file, command or branch; 80 cut it)."""
    verdict_word = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or _HANDOFF_LINE.match(line):
            continue
        m = _WHY_LINE.match(line)
        if m:
            if m.group(1).strip():
                return m.group(1).strip()[:WHY_MAX]
            verdict_word = verdict_word or re.sub(r"^VERDICT:\s*", "", line).split()[0].strip("*:.")
            continue
        return line[:WHY_MAX]
    return verdict_word[:WHY_MAX]


def _blocks_auto_retry(e, d, reason) -> bool:
    if not (e["ev"] == EV_RETRY and e.get("auto") and e.get("task") == d["task"] and e.get("role") == d["role"]):
        return False
    if code_of_reason(reason) != CODE_CHECK_ERROR:
        return True
    return not ("reason" in e or EVENT_REASON_CODE_KEY in e) or reason_code(e) == CODE_CHECK_ERROR


def auto_retry(log, evs, d, reason):
    """First unclear verdict of a role: run the agent once more. A CHECK-ERROR has its own single re-run: only an earlier auto retry for it (or one with no logged reason) blocks it. -> True when a retry was logged."""
    if d["role"] not in ROLES or not is_unclear(reason) or any(_blocks_auto_retry(e, d, reason) for e in evs):
        return False
    commits = _job_commits(log, d) if reason == NO_REPORT_REASON else []
    append_event(
        log,
        {
            "ev": "retry",
            "task": d["task"],
            "auto": True,
            "role": d["role"],
            "id": d["id"],
            "reason": reason,
            **report_fields(reason),
            "note": missing_note(d["role"], reason, commits),
            # a reviewer or script re-run keeps the dev's finished work; a session that never ran leaves no trace, so its rung is not counted
            **RERUN_FROM.get(SCRIPT if reason == NO_TURN_REASON else d["role"], {}),
        },
    )
    # a clean retry, no dev try consumed (the retry resets the task's history); the reason is kept for the retro
    append_jsonl(
        os.path.join(os.path.dirname(log), METRICS_LOG),
        {"ev": "auto_retry", "ts": now(), "id": d["id"], "task": d["task"], "role": d["role"], "reason": reason},
    )
    return True
