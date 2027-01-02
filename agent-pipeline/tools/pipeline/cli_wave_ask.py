"""The BLOCKED ask text of the wave driver: each ask with its cause, error tail and suggested retry command. cli_wave re-exports these names."""

import os
import re
import unicodedata

from .configuration import (
    ASK_PATH_RE,
    DEV,
    NON_AGENT_STEP_PREFIXES,
    ORCH_LOG,
    RETRY_NOTE_FLAG,
    RETRY_NOTE_RULE,
    REVIEW_STEP_PREFIX,
    REVIEWER,
    ROLES,
    TASKS_FILE,
    tool_cmd,
)
from .configuration.pr_gates import CI_RED_PREFIX
from .configuration.red_brief import RED_BRIEF_RE
from .tasks import parse_tasks
from .util import read_jsonl, read_text
from .verdicts import ESCALATE_DEFECT_RE

ASK_STEP_RE = re.compile(r"^(?P<step>[\w.-]+): (?P<cause>.+)$")  # "merge-b1: FAIL but no conflict ..." -> step, cause
ASK_CMD_RE = re.compile(r"`([^`]*\bretry --step \S+)`")  # a command the ask already suggests
ASK_TAIL_LINES = 5  # last lines of the named report shown as the error tail, when it has no summary line
ASK_SUMMARY_LINES = 12  # most report lines a summary shows: the verdict, the counts and the blocking findings
ASK_SUMMARY_CHARS = 200  # chars of each summary line, indent included
# report lines a summary keeps: the verdict, the red CI checks, counts and defect lines, bulleted or numbered;
# a defect line opens with a file:line cite (verdicts defect regex)
ASK_SUMMARY_RE = re.compile(
    r"\s*(?:[-*]\s*|\d+[.)]\s*)?(?:VERDICT:|counts\b|wrong\b|risky\b|ESCALATE\b|PLAN-ERROR\b|SPEC-CONFLICT\b|FAIL\b)"
    rf"|{CI_RED_PREFIX}|\s*(?:[-*]\s*|\d+[.)]\s*)?{ESCALATE_DEFECT_RE.pattern}"
)
# a summary line after which the last lines are shown too: the bare verdict word, a counts line, the exit code of a command, the red CI checks
ASK_BARE_RE = re.compile(
    r"\W*(?:VERDICT:\W*[\w-]+\W*$|counts\b|FAIL exit \d+ \(log: [^)]*\)$|(?:wrong|risky)\W*\d+\W+(?:risky|nit)\b)"
    rf"|{CI_RED_PREFIX}"
)
TASK_TITLE_RE = re.compile(
    r"\s*[-*]\s*(?:\[[ xX]\]\s*)?(?P<id>task-\d+)\b\s*(?:L\d+:\s*)?(?P<title>.*?)(?:\s[-\u2013\u2014]\s*(?:review|depends|type)\b.*)?$"
)  # a TASKS.md bullet: the task id and its title (the text before its ` - review` / ` - depends` / ` - type` fields)
ASK_REVIEW_MARK = "review failed"  # an ask cause that carries the reviewer's findings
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


def _task_titles(stage):
    """-> {task id: title} from the TASKS.md bullets of a stage; empty when the stage has no TASKS.md."""
    path = os.path.join(stage, TASKS_FILE)
    titles: dict[str, str] = {}
    if os.path.isfile(path):
        for line in read_text(path).splitlines():
            m = TASK_TITLE_RE.match(line)
            if m:
                titles.setdefault(m["id"], m["title"].strip())
    return titles


def _whole(path):
    """-> the text of the report PATH, indented: no line of it is an ask of its own."""
    return f"{path}:\n" + "\n".join(f"    {_escape_nonprintable(x)}" for x in read_text(path).splitlines() if x.strip())


def _ask_tail(line):
    """Summary of the first report file the ask names that exists: its verdict, counts and blocking lines. When none of them names a cause
    (ASK_BARE_RE: a script stop writes it as plain text), its last lines, after the verdict and counts lines they leave out.

    The whole text of a file that a red check left after the last dev run (steps_red.stop): it is short. A note when the ask names no report file.
    """
    for path in ASK_PATH_RE.findall(line):
        if os.path.isfile(path):
            if re.match(RED_BRIEF_RE, os.path.basename(path)):
                return _whole(path)
            lines = [x for x in read_text(path).splitlines() if x.strip()]
            picked = [x for x in lines if ASK_SUMMARY_RE.match(x)][:ASK_SUMMARY_LINES]
            if any(not ASK_BARE_RE.match(x) for x in picked):
                return f"summary, {path}:\n" + "\n".join(f"    {_escape_nonprintable(x)}"[:ASK_SUMMARY_CHARS] for x in picked)
            tail = lines[-ASK_TAIL_LINES:]
            return f"error tail, {path}:\n" + "\n".join(f"    {_escape_nonprintable(x)}" for x in [*(x for x in picked if x not in tail), *tail])
    return "error tail: none, the ask names no report file"


def _retry_role(step, cause):
    """-> the role a retry of STEP runs: '' for a merge or script step (no agent, no note), REVIEWER for a review step or a review-failed ask, else DEV."""
    prefix = re.split(r"[-.]", step, maxsplit=1)[0]
    if prefix in NON_AGENT_STEP_PREFIXES:
        return ""
    return REVIEWER if prefix == REVIEW_STEP_PREFIX or ASK_REVIEW_MARK in cause else DEV


def ask_text(a, msg, known=None):
    """Each ask with its cause, error tail and suggested command; a repeated identical ask is one entry with a count. known: see open_asks."""
    out = []
    titles = _task_titles(a.stage)
    for step, cause, line, count, details in _ask_groups(msg, known):
        head = f"{step}: {cause}" if step else cause
        out.append(f"{head} (x{count})" if count > 1 else head)
        task = re.search(r"task-\d+", step)
        if task and task.group(0) in titles:
            out.append(f"  task: {_escape_nonprintable(titles[task.group(0)])}")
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
