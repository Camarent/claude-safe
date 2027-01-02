"""The red commands of a test run or task gate report: the failing test names and the decisive lines of each, and the brief a dev gets from them. Text only:
nothing here runs a command (red_origin.py does)."""

import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from audit.gate_tail import is_warning

from .configuration.pr_gates import ANSI_CODE
from .configuration.red_brief import (
    RED_ALLOWED_NOTE,
    RED_BRIEF_HEAD,
    RED_CUT_CMD,
    RED_CUT_RE,
    RED_DECISIVE_RE,
    RED_DROPPED,
    RED_ELSEWHERE,
    RED_END_RE,
    RED_HEAD_RE,
    RED_LINE_CHARS,
    RED_LINES_MAX,
    RED_LOCATION_LINES,
    RED_LOCATION_RE,
    RED_NAMES_MAX,
    RED_NO_NAMES,
    RED_ORIGINS,
    RED_OWN_NOTE,
    RED_PASSED_NAME_RES,
    RED_STOP_HEAD,
    RED_STOP_TRIED,
    RED_TEST_NAME_RES,
    RED_TIMED_OUT_HEAD,
    RED_TIMED_OUT_RE,
    RED_UNKNOWN,
    RED_ZERO_RE,
)
from .red_record import Origin
from .util import read_text


@dataclass(frozen=True, slots=True)
class Red:
    """One red command of a report: its failing test names and its decisive output lines, both uncut, and whether its time limit ended it."""

    cmd: str
    names: tuple[str, ...]
    lines: tuple[str, ...]
    timed_out: bool = False


@dataclass(frozen=True, slots=True)
class RedReport:
    """One red script report: what ran, its file, whether a rebase dropped the result, and the record of where its reds began."""

    what: str
    file: str
    dropped: bool = False
    origin: Origin = Origin()


def _clean(output) -> list[str]:
    """-> the lines of OUTPUT without colour codes, blank lines and coverage warnings."""
    lines = (ANSI_CODE.sub("", line).rstrip() for line in output.splitlines())
    return [line for line in lines if line.strip() and not is_warning(line)]


def failing_names(output) -> tuple[str, ...]:
    """-> the failing tests OUTPUT names, each once, in its order."""
    return _names(output, RED_TEST_NAME_RES)


def passed_names(output) -> tuple[str, ...]:
    """-> the tests OUTPUT reports as passed, each once, in its order; a runner names them only when it is told to."""
    return _names(output, RED_PASSED_NAME_RES)


def _names(output, patterns) -> tuple[str, ...]:
    found = (m[1].strip() for line in _clean(output) for m in [next(filter(None, (r.search(line) for r in patterns)), None)] if m)
    return tuple(dict.fromkeys(found))


def names_file(text: str, paths: Iterable[str]) -> bool:
    """-> True when TEXT, a failing test or an output line, names one of the files PATHS: its path, its file name, or its stem before a dot
    (`test_x.Case`)."""
    return any(path in text or re.search(rf"(?<![\w/]){re.escape(os.path.splitext(os.path.basename(path))[0])}\.", text) for path in paths)


def _location_of(lines, at) -> str:
    """-> the nearest line above lines[AT] that names a file and a line, when lines[AT] names none itself; "" without one."""
    if RED_LOCATION_RE.search(lines[at]):
        return ""
    return next((line for line in reversed(lines[max(0, at - RED_LOCATION_LINES) : at]) if RED_LOCATION_RE.search(line)), "")


def decisive_lines(output) -> tuple[str, ...]:
    """-> the lines of OUTPUT that say what failed, each once and with the place above it; its last lines when none does."""
    lines = _clean(output)
    hits = [i for i, line in enumerate(lines) if RED_DECISIVE_RE.search(RED_ZERO_RE.sub("", line))]
    if not hits:
        return tuple(lines[-RED_LINES_MAX:])
    return tuple(dict.fromkeys(text.strip() for i in hits for text in (_location_of(lines, i), lines[i]) if text))


def _red(cmd, block, head="") -> Red:
    """-> the red command CMD from BLOCK, the report text behind its HEAD line."""
    end = RED_END_RE.search(block)
    output = "\n".join(line for line in block[: end.start() if end else None].splitlines() if not line.startswith(RED_ORIGINS))
    timed_out = head.endswith(RED_TIMED_OUT_HEAD) or RED_TIMED_OUT_RE.match(block) is not None
    return Red(cmd, failing_names(output), decisive_lines(output), timed_out)


def parse(report) -> list[Red]:
    """-> the red commands of the script report text REPORT; [] when it is red for another reason (a finding of a scan, a write outside the job)."""
    heads = list(RED_HEAD_RE.finditer(report))
    if not heads and (cut := RED_CUT_RE.match(report)):
        return [_red(RED_CUT_CMD, report[cut.end() :])]
    out = []
    for i, head in enumerate(heads, 1):
        block = report[head.end() : heads[i].start() if i < len(heads) else len(report)]
        out.append(_red(next(filter(None, head.groups())), block, head[0]))
    return out


def _cut(text) -> str:
    return text if len(text) <= RED_LINE_CHARS else text[:RED_LINE_CHARS] + " ..."


def _capped(items, limit) -> list[str]:
    left = len(items) - limit
    return [_cut(x) for x in items[:limit]] + ([f"... {left} more in the full output"] if left > 0 else [])


def _check_text(report: RedReport) -> str:
    text = read_text(report.file)
    out = [f"## {report.what}{RED_DROPPED if report.dropped else ''}"]
    reds = parse(text)
    if not reds:  # no command ran: the report itself says why
        out += _capped(text.splitlines(), RED_LINES_MAX)
    for red in reds:
        out += [
            f"Failing tests: {', '.join(_capped(red.names, RED_NAMES_MAX)) or RED_NO_NAMES}",
            "Decisive lines:",
            *(f"    {line}" for line in _capped(red.lines, RED_LINES_MAX)),
            f"Command: {_cut(red.cmd)}",
        ]
    return "\n".join([*out, *report.origin.lines, f"Full output: {report.file}"])


def brief(reports: Sequence[RedReport], ran: str, earlier: Iterable[str]) -> str:
    """-> the rework text of a dev for the red REPORTS, newest first. RAN: the dev runs the task had; EARLIER: the files of the older red runs."""
    parts = [RED_BRIEF_HEAD, *map(_check_text, reports)]
    if any(report.origin.reproduced for report in reports):
        parts.append(RED_ALLOWED_NOTE)
    if any(line.startswith((RED_ELSEWHERE, RED_UNKNOWN)) for report in reports for line in report.origin.lines):
        parts.append(RED_OWN_NOTE)
    if ran:
        parts.append(f"Dev runs on this task so far: {ran}.")
    return _joined(parts, earlier)


def stopped(reports: Sequence[RedReport], tried: Sequence[str], earlier: Iterable[str]) -> str:
    """-> the text on the red REPORTS for who takes over after the last dev run: what failed, where it began, and TRIED, one line per dev run. EARLIER: as in
    brief."""
    parts = [RED_STOP_HEAD, *map(_check_text, reports)]
    if tried:
        parts.append("\n".join([RED_STOP_TRIED, *(f"- {line}" for line in tried)]))
    return _joined(parts, earlier)


def _joined(parts: list[str], earlier: Iterable[str]) -> str:
    older = [path for path in earlier if os.path.isfile(path)]
    return "\n\n".join([*parts, *([f"Output of the red runs before those: {' '.join(older)}"] if older else [])]) + "\n"
