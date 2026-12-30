"""gate_failures: the test ids a gate's qrun output names, and whether a job run fails only tests its stage base fails too."""

import collections
import re

from pipeline.configuration import FAIL_ID_RES, FAIL_IDS_SHOWN, QRUN_CUT_MARK, QRUN_FAIL_HEAD_RE

# the upper folders of an absolute path (the last one stays): the job worktree and the base differ there
ABSOLUTE_DIRS_RE = re.compile(r"(?<![\w.])/(?:[^\s:/]+/)+(?=[^\s:/]+/)")


def full_text(text):
    """-> the whole output of one qrun run, or None when the output is cut (QRUN_CUT_MARK) and the full log its head line names cannot be read."""
    if QRUN_CUT_MARK not in text:
        return text
    head = re.search(QRUN_FAIL_HEAD_RE, text)
    if not head:
        return None
    try:
        with open(head.group(1), encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def same_failures(job_text, base_text):
    """-> True when the job run fails only tests the base run fails too.
    Both runs must name test ids or both must name none: a job naming ids the base does not, or a base naming ids the job does not, is not cleared.
    Two runs that name no test id (lint, type check) are compared by their finding lines (_findings): a line the base has not is the job's own.
    A cut output is read from its full log (full_text); an output whose full log is unreadable is never cleared."""
    job_full, base_full = full_text(job_text), full_text(base_text)
    if job_full is None or base_full is None:
        return False
    job, base = failing_test_ids(job_full), failing_test_ids(base_full)
    if not job and not base:
        return not _findings(job_full) - _findings(base_full)
    return bool(job) == bool(base) and set(job) <= set(base)


def _findings(text):
    """-> the output lines of a run with their counts, comparable between two checkouts: numbers (line, column, seconds; not a rule code such as
    F401) and the upper folders of an absolute path are blanked. A second finding of the same text in one file still counts as one more."""
    body = re.sub(QRUN_FAIL_HEAD_RE, "", text)
    return collections.Counter(re.sub(r"(?<![A-Za-z\d])\d+", "0", ABSOLUTE_DIRS_RE.sub("", line)).strip() for line in body.splitlines() if line.strip())


def failing_test_ids(text):
    """-> every failing test id a gate's output names (FAIL_ID_RES), in order, unique, not cut to FAIL_IDS_SHOWN. qrun's head line is no id."""
    body = re.sub(QRUN_FAIL_HEAD_RE, "", text)
    return list(dict.fromkeys(m for rx in FAIL_ID_RES for m in re.findall(rx, body)))


def failing_ids(text):
    """-> the failing test ids a gate's output names (FAIL_ID_RES), in order, unique, at most FAIL_IDS_SHOWN."""
    return failing_test_ids(text)[:FAIL_IDS_SHOWN]
