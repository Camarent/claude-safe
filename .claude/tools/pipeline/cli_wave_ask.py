"""The BLOCKED ask text of the wave driver: each ask with its cause, error tail and suggested retry command. cli_wave re-exports these names."""

import os
import re
import unicodedata

from .configuration import DEV, NON_AGENT_STEP_PREFIXES, RETRY_NOTE_FLAG, RETRY_NOTE_RULE, REVIEW_STEP_PREFIX, REVIEWER, ROLES, tool_cmd
from .util import read_text

ASK_STEP_RE = re.compile(r"^(?P<step>[\w.-]+): (?P<cause>.+)$")  # "merge-w1: FAIL but no conflict ..." -> step, cause
ASK_PATH_RE = re.compile(r"\S+\.md\b")  # a report file named in the ask
ASK_CMD_RE = re.compile(r"`([^`]*\bretry --step \S+)`")  # a command the ask already suggests
ASK_TAIL_LINES = 5  # last lines of the named report shown as the error tail
ASK_REVIEW_MARK = "review failed"  # an ask cause that carries the reviewer's findings
ASK_FINDINGS_LINES = 30  # report lines shown for such an ask (the findings and their fixes)
ASK_ESCAPE_CATEGORIES = ("Cc", "Cf")  # unicode categories shown escaped in an error tail: control (Cc) and format, zero-width and bidi (Cf)


def open_asks(msg):
    """-> [(step, cause, first raw line, count)] per repeated identical ask (same step and cause, paths ignored), in order."""
    seen: dict[tuple[str, str], list] = {}
    for line in (x.strip() for x in msg.splitlines()):
        if not line:
            continue
        m = ASK_STEP_RE.match(line)
        step, cause = (m["step"], m["cause"]) if m else ("", line)
        key = (step, ASK_PATH_RE.sub("<path>", cause))
        if key in seen:
            seen[key][3] += 1
        else:
            seen[key] = [step, cause, line, 1]
    return [tuple(e) for e in seen.values()]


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


def _ask_text(a, msg):
    """Each ask with its cause, error tail and suggested command; a repeated identical ask is one entry with a count."""
    out = []
    for step, cause, line, count in open_asks(msg):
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
    return "\n".join(out)
