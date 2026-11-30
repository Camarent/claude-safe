"""Report verdicts for the orchestrator: read a finished agent's report, name the verdict, say why, retry an unclear one once."""

import os
import re

from .cli_retry import WHY_MAX
from .configuration import EV_RETRY, METRICS_LOG
from .util import append_event, append_jsonl, now
from .verdicts import ROLES, is_unclear, missing_note, verdict


def _report_verdict(d, text, report_id=""):
    if d["role"] not in ROLES:
        return ("REPORTED", "") if text.strip() else ("MISSING", "no report file written")
    if not text.strip():
        return ROLES[d["role"]][1], "no report file written"
    return verdict(d["role"], text, report_id)


_WHY_LINE = re.compile(r"^(?:VERDICT:\s*)?(?:BLOCKED|ESCALATE|FAIL|PASS|DONE|OK)\b:?\s*(.*)$")
_HANDOFF_LINE = re.compile(r"^\W*REPORT\s+\S+\W*$")  # the agent's last reply line `REPORT <id>`: a handoff, never a reason


def _report_why(text):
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


def _auto_retry(log, evs, d, reason):
    """First unclear verdict of a role: run the agent once more. -> True when a retry was logged."""
    if (
        d["role"] not in ROLES
        or not is_unclear(reason)
        or any(e["ev"] == EV_RETRY and e.get("auto") and e.get("task") == d["task"] and e.get("role") == d["role"] for e in evs)
    ):
        return False
    append_event(
        log,
        {
            "ev": "retry",
            "task": d["task"],
            "auto": True,
            "role": d["role"],
            "note": missing_note(d["role"], reason),
            **({"from": "review"} if d["role"] == "reviewer" else {}),
        },
    )
    # a clean retry, no dev try consumed (the retry resets the task's history); the reason is kept for the retro
    append_jsonl(
        os.path.join(os.path.dirname(log), METRICS_LOG),
        {"ev": "auto_retry", "ts": now(), "id": d["id"], "task": d["task"], "role": d["role"], "reason": reason},
    )
    return True
