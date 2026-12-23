"""The shared no-line-cites check: finds line cites (`file.ext:N`, `file.ext:N-M`, prose `line N` / `lines N-M`) in text. The plan check runs it on a Done line that asks for no line cites; the planner rule (architect.md) names it."""

import os

from . import task_text
from .configuration import COVERS_NO_LINE_CITES, LINE_CITE_ASK_RE, LINE_CITE_PREFIX, LINE_CITE_RE
from .util import read_text


def asks_no_line_cites(text, done_value) -> bool:
    """-> True when TEXT's Covers header names `no_line_cites`, or, without a valid header, when DONE_VALUE (one Done line) asks for no line cites (LINE_CITE_ASK_RE)."""
    decided = task_text.declared(text, COVERS_NO_LINE_CITES)
    if decided is not None:
        return decided
    return bool(LINE_CITE_ASK_RE.search(done_value))


def find_line_cites(text) -> list[str]:
    """-> every line cite in TEXT, in order (`path.ext:N`, `path.ext:N-M`, `line N`, `lines N-M`); [] when TEXT names none."""
    return [m.group(0) for m in LINE_CITE_RE.finditer(text)]


def check_no_line_cites(d, tid) -> list[str]:
    """`line-cite:` errors: a Done line of the task asks for no line cites and that Done line names one. A Done line without that ask is not checked; one error per such Done line."""
    text = read_text(os.path.join(d, tid + ".md"))
    problems = []
    for _, value in task_text.lines(text, "Done"):
        if not asks_no_line_cites(text, value):
            continue
        hits = find_line_cites(value)
        if hits:
            problems.append(f"{LINE_CITE_PREFIX} {tid}: its Done asks for no line cites but names {', '.join(hits)}: cite the symbol instead")
    return problems
