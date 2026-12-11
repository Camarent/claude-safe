"""The shared no-line-cites check: finds line cites (`file.ext:N`, `file.ext:N-M`, prose `line N` / `lines N-M`) in text. The plan check runs it on a Done line that asks for no line cites; the planner rule (architect.md) names it."""

import os

from . import task_text
from .configuration import LINE_CITE_ASK_RE, LINE_CITE_PREFIX, LINE_CITE_RE
from .util import read_text


def find_line_cites(text) -> list[str]:
    """-> every line cite in TEXT, in order (`path.ext:N`, `path.ext:N-M`, `line N`, `lines N-M`); [] when TEXT names none."""
    return [m.group(0) for m in LINE_CITE_RE.finditer(text)]


def check_no_line_cites(d, tid) -> list[str]:
    """`line-cite:` errors: a Done line of the task asks for no line cites and that Done line names one. A Done line without that ask is not checked; one error per such Done line."""
    text = read_text(os.path.join(d, tid + ".md"))
    problems = []
    for _, value in task_text.lines(text, "Done"):
        if not LINE_CITE_ASK_RE.search(value):
            continue
        hits = find_line_cites(value)
        if hits:
            problems.append(f"{LINE_CITE_PREFIX} {tid}: its Done asks for no line cites but names {', '.join(hits)}: cite the symbol instead")
    return problems
