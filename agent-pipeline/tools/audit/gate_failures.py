"""gate_failures: the test ids a gate's qrun output names, and whether a job run fails only tests its stage base fails too."""

import collections
import functools
import os
import re

from pipeline.configuration import FAIL_IDS_SHOWN, QRUN_CUT_MARK, QRUN_FAIL_HEAD_RE
from pipeline.lang_failures import failures, incomplete, is_progress, read_failures

# the upper folders of an absolute path (the last one stays): the job worktree and the base differ there
ABSOLUTE_DIRS_RE = re.compile(r"(?<![\w.])/(?:[^\s:/]+/)+(?=[^\s:/]+/)")
NUMBER_RE = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?")
PATH_LINE_RE = re.compile(r"(\.[A-Za-z]\w*):\d+\b")  # a.py:12
# what differs between two runs of the same finding: where it stands, how long the run took, how many clean files it saw
POSITION_RES = tuple(
    re.compile(rx)
    for rx in (
        r"@@ [-+,\d ]+ @@",  # a diff hunk
        r"^\d+(?::\d+)?(?=\s*\|)|^\d+:\d+\b",  # a source line number before `|`, an eslint finding
        r"(?<=\S):\d+(?::\d+|(?=:))",  # path:12:3 and path:12:
        r"\(\d+,\s?\d+\)",  # tsc: a.ts(12,5)
        r"(?i)\b(?:line|col|column) \d+\b|\blines \d+\s?-\s?\d+\b",
        r"\b\d+(?:\.\d+)?\s?(?:ms|s|secs?|seconds)\b",
        r"\b\d+ (?:source )?files? (?:already formatted|left unchanged|would be left unchanged|checked|analyzed)|\(checked \d+ source files?\)",
    )
)


def full_text(text):
    """-> the whole output of one qrun run, read from the full log its head line names: qrun shows a red run in parts. Without a readable log it is TEXT,
    or None when TEXT is cut (QRUN_CUT_MARK)."""
    head = re.search(QRUN_FAIL_HEAD_RE, text)
    try:
        with open(head.group(1) if head else "", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None if QRUN_CUT_MARK in text else text


def same_failures(job_text, base_text, job_root="", base_root=""):
    """-> True when the job run fails only what the base run fails too.
    Both runs must name failed tests or both must name none: a job naming ids the base does not, one id more often than the base, or a base naming ids the
    job does not, is not cleared.
    Two runs that name no test (lint, type check, a runner the table configuration.languages does not hold) are compared by their finding lines (_findings): a
    line the base has not, or one whose number (a complexity, a size, a count) is above the base's, is the job's own. So are two runs that name a file,
    package or program which failed as a whole: its name says nothing about a second fault in it. JOB_ROOT and BASE_ROOT are the folders the runs checked.
    The output is read from its full log (full_text); a cut output whose full log is unreadable is never cleared."""
    job_full, base_full = full_text(job_text), full_text(base_text)
    if job_full is None or base_full is None:
        return False
    (job, job_lines), (base, base_lines) = (_read(text, root) for text, root in ((job_full, job_root), (base_full, base_root)))
    ids, known_ids = (collections.Counter(f.id for f in found) for found in (job, base))
    if bool(ids) != bool(known_ids) or ids - known_ids:
        return False
    if ids and not any(f.whole for f in job):
        return True
    known = _findings(base_lines)
    return all(_covered(found, known.get(line, [])) for line, found in _findings(job_lines).items())


def _read(text, root):
    """-> (the failures a run names, its other lines) with the checkout folder ROOT cut out of every path."""
    bare = re.sub(QRUN_FAIL_HEAD_RE, "", text)
    for folder in sorted({r.rstrip("/") for r in (root, os.path.realpath(root)) if r}, key=len, reverse=True) if root else []:
        bare = re.sub(re.escape(folder) + r"(?:/|(?![\w.-]))", "", bare)
    return read_failures(bare)


def _findings(lines):
    """-> {line with its numbers blanked: the numbers of each such line} of the LINES of a run, comparable between two checkouts: the upper folders of
    an absolute path are removed, positions and durations (POSITION_RES) blanked. A rule code such as F401 is no number. Lines that only tell the progress
    of the run are left out, unless there are no others."""
    found = collections.defaultdict(list)
    for raw in [line for line in lines if not is_progress(line)] or lines:
        placed = PATH_LINE_RE.sub(r"\1@", ABSOLUTE_DIRS_RE.sub("", raw).strip())
        line = functools.reduce(lambda out, rx: rx.sub("@", out), POSITION_RES, placed)
        if line:
            found[NUMBER_RE.sub("0", line)].append([float(n) for n in NUMBER_RE.findall(line)])
    return found


def _covered(found, known):
    """-> True when each number row of FOUND has its own row in KNOWN with no smaller number: the base has as many such findings, none milder."""
    left = sorted(known)
    for row in sorted(found, reverse=True):
        match = next((k for k in left if all(a <= b for a, b in zip(row, k, strict=True))), None)
        if match is None:
            return False
        left.remove(match)
    return True


def failing_test_ids(text):
    """-> every failing test id a gate's output names, unique, not cut to FAIL_IDS_SHOWN. qrun's head line is no id."""
    return [f.id for f in failures(re.sub(QRUN_FAIL_HEAD_RE, "", text))]


def failing_ids(text):
    """-> the failing test ids a gate's output names, unique, at most FAIL_IDS_SHOWN."""
    return failing_test_ids(text)[:FAIL_IDS_SHOWN]


def unseen(text):
    """-> what a red run may hide although every failure it names is known, "" when nothing: it ended early, or it names only a whole file or program."""
    whole = full_text(text) or text
    names = [f.id for f in failures(re.sub(QRUN_FAIL_HEAD_RE, "", whole)) if f.whole]
    parts = [f"it names no single test of {', '.join(names[:FAIL_IDS_SHOWN])}"] if names else []
    return "; ".join([*([why] if (why := incomplete(whole)) else []), *parts])
