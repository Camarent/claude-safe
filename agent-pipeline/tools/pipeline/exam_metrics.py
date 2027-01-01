"""The numbers of one examiner session for its row in metrics.jsonl: what its context grew to, and per look its place, verdict, answers and share of the cost.

They come from the transcript and from the blocks. A session without a transcript (another provider) has the verdicts only."""

import json
import os
import re
from dataclasses import dataclass, field

from .configuration import REPORT_INPUT_SUFFIX, REPORTS_DIR, WORK_DIR
from .configuration.exam_batches import EXAM_ENTRY_FIELD
from .exam_blocks import block_path, look_of
from .exam_proof import judged
from .open_findings import looks_of
from .session_totals import answers_in, transcript_paths
from .util import read_text

_ENTRY_RE = re.compile(rf'"{EXAM_ENTRY_FIELD}"\s*:\s*("[^"]*")')


@dataclass(slots=True)
class _Seen:
    """What a transcript shows: the context after the last answer, the files the Read tool opened outside the work folder, the answers up to the last report
    on each look, in the order of their first reports."""

    context: int = 0
    files: set[str] = field(default_factory=set)
    answers: dict[str, int] = field(default_factory=dict)


def _reported_look(name: str, call: dict, looks: dict) -> str:
    """-> the look of LOOKS whose report input the tool call (NAME, CALL) writes; "" for any other call."""
    if name != "Write" or not str(call.get("file_path")).endswith(REPORT_INPUT_SUFFIX):
        return ""
    found = _ENTRY_RE.search(str(call.get("content")))
    return look_of(looks, json.loads(found[1]) if found else None)


def _seen(sid: str, looks: dict) -> _Seen:
    """-> what the transcripts of session SID with LOOKS show. An answer belongs to the look that is reported next; one after the last report to that look."""
    seen, ids, open_answers, last = _Seen(), set[str](), 0, ""
    for path in transcript_paths(sid):
        for message, context, calls in answers_in(path):
            open_answers += message not in ids
            ids.add(message)
            seen.context = context
            for name, call in calls:
                if name == "Read" and f"/{WORK_DIR}/" not in str(call.get("file_path")):
                    seen.files.add(str(call.get("file_path")))
                if look := _reported_look(name, call, looks):
                    seen.answers[look] = seen.answers.get(look, 0) + open_answers
                    open_answers, last = 0, look
    if last:
        seen.answers[last] += open_answers
    return seen


def session_fields(stage_dir: str, rid: str, used: dict) -> dict:
    """-> the numbers of session RID of STAGE_DIR with the usage USED; {} when it holds no looks. Its looks stand in the order it reported them. Its cost is
    shared by their answers, and evenly without a transcript, so the shares of an entry over all sessions are its cost with every rerun."""
    looks = looks_of(os.path.join(stage_dir, REPORTS_DIR, f"report-{rid}.md"))
    if not looks:
        return {}
    seen = _seen(str(used.get("sid") or ""), looks)
    done = [look for look in dict.fromkeys([*seen.answers, *looks]) if os.path.isfile(block_path(stage_dir, rid, look))]
    paid = done or list(looks)
    weights = {look: seen.answers.get(look, 0) for look in paid}
    if not any(weights.values()):
        weights = dict.fromkeys(paid, 1)
    usd = float(used.get("cost_usd") or 0)
    rows = [
        {
            "look": look,
            "verdict": judged(read_text(block_path(stage_dir, rid, look))) if look in done else "",
            "answers": seen.answers.get(look, 0),
            "usd": round(usd * weights[look] / sum(weights.values()), 4),
        }
        for look in paid
    ]
    return {"end_context": seen.context, "files_read": len(seen.files), "looks": rows, "missed": [look for look in looks if look not in done]}
