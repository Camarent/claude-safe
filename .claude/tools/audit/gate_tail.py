"""gate_tail: the lines of a gate log that a gate report shows, failing tests first and coverage tool warnings left out."""

import re

from pipeline.configuration import GATE_FAIL_RE, GATE_WARN_RES

_FAIL = re.compile(GATE_FAIL_RE)
_WARN = tuple(re.compile(pattern) for pattern in GATE_WARN_RES)


def _is_warning(line: str) -> bool:
    """True when LINE is a coverage tool warning (GATE_WARN_RES): noise, never shown in a report."""
    return any(pattern.search(line) for pattern in _WARN)


def gate_tail(out: str, n: int) -> str:
    """-> at most N lines of gate log OUT: every FAIL or FAILED line first (in log order), then the last lines that are left to fill N; coverage warnings dropped. N 0 or less -> ""."""
    if n <= 0:
        return ""
    kept = [line for line in out.rstrip().splitlines() if not _is_warning(line)]
    fails = [line for line in kept if _FAIL.search(line)]
    rest = [line for line in kept if not _FAIL.search(line)]
    room = n - len(fails[:n])
    tail = rest[-room:] if room else []
    return "\n".join(fails[:n] + tail)
