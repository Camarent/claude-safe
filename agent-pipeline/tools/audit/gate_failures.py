"""gate_failures: the test ids a gate's qrun output names, and whether a job run fails only tests its stage base fails too."""

import re

from pipeline.configuration import FAIL_ID_RES, FAIL_IDS_SHOWN, QRUN_CUT_MARK, QRUN_FAIL_HEAD_RE


def _run_ids(text):
    """-> the failing test ids of one qrun output, or None when the output is cut (QRUN_CUT_MARK) and the full log its head line names cannot be read."""
    if QRUN_CUT_MARK not in text:
        return failing_test_ids(text)
    head = re.search(QRUN_FAIL_HEAD_RE, text)
    if not head:
        return None
    try:
        with open(head.group(1), encoding="utf-8", errors="replace") as fh:
            return failing_test_ids(fh.read())
    except OSError:
        return None


def _same_failures(job_text, base_text):
    """-> True when the job run fails only tests the base run fails too.
    Both runs must name test ids or both must name none: a job naming ids the base does not, or a base naming ids the job does not, is not cleared.
    A cut output is read from its full log (_run_ids); an output whose full log is unreadable is never cleared."""
    job, base = _run_ids(job_text), _run_ids(base_text)
    if job is None or base is None:
        return False
    return bool(job) == bool(base) and set(job) <= set(base)


def failing_test_ids(text):
    """-> every failing test id a gate's output names (FAIL_ID_RES), in order, unique, not cut to FAIL_IDS_SHOWN. qrun's head line is no id."""
    body = re.sub(QRUN_FAIL_HEAD_RE, "", text)
    return list(dict.fromkeys(m for rx in FAIL_ID_RES for m in re.findall(rx, body)))


def failing_ids(text):
    """-> the failing test ids a gate's output names (FAIL_ID_RES), in order, unique, at most FAIL_IDS_SHOWN."""
    return failing_test_ids(text)[:FAIL_IDS_SHOWN]
