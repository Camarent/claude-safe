"""The BLOCKED ask text of the wave driver: each ask with its cause, error tail and suggested retry command. cli_wave re-exports these names."""

import os
import re
import unicodedata

from .configuration import DEV, NON_AGENT_STEP_PREFIXES, ORCH_LOG, RETRY_NOTE_FLAG, RETRY_NOTE_RULE, REVIEW_STEP_PREFIX, REVIEWER, ROLES, TASKS_FILE, tool_cmd
from .tasks import parse_tasks
from .util import read_jsonl, read_text

ASK_STEP_RE = re.compile(r"^(?P<step>[\w.-]+): (?P<cause>.+)$")  # "merge-w1: FAIL but no conflict ..." -> step, cause
ASK_PATH_RE = re.compile(r"\S+\.md\b")  # a report file named in the ask
ASK_CMD_RE = re.compile(r"`([^`]*\bretry --step \S+)`")  # a command the ask already suggests
ASK_TAIL_LINES = 5  # last lines of the named report shown as the error tail
ASK_REVIEW_MARK = "review failed"  # an ask cause that carries the reviewer's findings
ASK_FINDINGS_LINES = 30  # report lines shown for such an ask (the findings and their fixes)
ASK_ESCAPE_CATEGORIES = ("Cc", "Cf")  # unicode categories shown escaped in an error tail: control (Cc) and format, zero-width and bidi (Cf)


def known_steps(stage: str) -> set[str]:
    """The step ids a stage knows: the task ids of its TASKS.md and every step named in its orch.jsonl. Empty for a stage with neither file."""
    known = {row["id"] for row in parse_tasks(os.path.join(stage, TASKS_FILE))}
    known.update(ev["task"] for ev in read_jsonl(os.path.join(stage, ORCH_LOG)) if isinstance(ev.get("task"), str))
    return known


def _is_detail(raw, known):
    """True when a raw line belongs to the ask above: indented, or (with known steps) an unindented 'word: text' line whose word is no known step."""
    if raw[:1].isspace():
        return True
    m = ASK_STEP_RE.match(raw)
    return known is not None and m is not None and m["step"] not in known


def _ask_groups(msg, known=None):
    """-> [[step, cause, first raw line, count, details]] per repeated identical ask (same step and cause, paths ignored), in order.

    details: the unindented detail lines of the ask (see _is_detail), in order, stripped; indented ones are dropped.
    """
    groups: dict[tuple[str, str], list] = {}
    above = None  # key of the ask the next detail line belongs to
    for raw in msg.splitlines():
        if not raw.strip():
            continue
        if above is not None and _is_detail(raw, known):
            if not raw[:1].isspace():
                groups[above][4].append(raw.strip())
            continue
        m = ASK_STEP_RE.match(raw)
        step, cause = (m["step"], m["cause"]) if m else ("", raw.strip())
        key = (step, ASK_PATH_RE.sub("<path>", cause))
        if key in groups:
            groups[key][3] += 1
        else:
            groups[key] = [step, cause, raw.strip(), 1, []]
        above = key
    return list(groups.values())


def open_asks(msg, known=None):
    """-> [(step, cause, first raw line, count)] per repeated identical ask (same step and cause, paths ignored), in order.

    known: the step ids of the stage (see known_steps); None: only indented lines are detail. An indented first line is an ask with no step.
    """
    return [tuple(g[:4]) for g in _ask_groups(msg, known)]


_ask_entries = open_asks  # the name cli_wave imports


def _escape_nonprintable(text):
    """Show zero-width, bidi and control characters (tab kept) as \\uXXXX escapes; printable text unchanged."""
    return "".join(f"\\u{ord(ch):04X}" if ch != "\t" and unicodedata.category(ch) in ASK_ESCAPE_CATEGORIES else ch for ch in text)


def _ask_tail(line):
    """Last lines of the report file the ask names (first one that exists), or a note when it names none."""
    count = ASK_FINDINGS_LINES if ASK_REVIEW_MARK in line else ASK_TAIL_LINES
    for path in ASK_PATH_RE.findall(line):
        if os.path.isfile(path):
            tail = [x for x in read_text(path).splitlines() if x.strip()][-count:]
            return f"error tail, {path}:\n" + "\n".join(f"    {_escape_nonprintable(x)}" for x in tail)
    return "error tail: none, the ask names no report file"


def _retry_role(step, cause):
    """-> the role a retry of STEP runs: '' for a merge or script step (no agent, no note), REVIEWER for a review step or a review-failed ask, else DEV."""
    prefix = re.split(r"[-.]", step, maxsplit=1)[0]
    if prefix in NON_AGENT_STEP_PREFIXES:
        return ""
    return REVIEWER if prefix == REVIEW_STEP_PREFIX or ASK_REVIEW_MARK in cause else DEV


def _ask_text(a, msg, known=None):
    """Each ask with its cause, error tail and suggested command; a repeated identical ask is one entry with a count. known: see open_asks."""
    out = []
    for step, cause, line, count, details in _ask_groups(msg, known):
        head = f"{step}: {cause}" if step else cause
        out.append(f"{head} (x{count})" if count > 1 else head)
        out.append("  " + _ask_tail(line))
        cmd = ASK_CMD_RE.search(line)
        role = _retry_role(step, cause) if step else ""
        if cmd:
            suggested = f"`{cmd.group(1)}{RETRY_NOTE_FLAG if role else ''}`"
        elif step:
            suggested = f"`{tool_cmd('orch.py')} retry --step {step}{RETRY_NOTE_FLAG if role else ''}`"
        else:
            suggested = f"`{tool_cmd('wave.py')} run --stage {a.stage}` after the fix"
        out.append(f"  suggested: {suggested}")
        if role:
            out.append("  " + RETRY_NOTE_RULE.format(verdicts="|".join(ROLES[role][0])))
        out.extend("  " + x for x in details)
    return "\n".join(out)
