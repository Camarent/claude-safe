"""The findings an audit report ranks as blocking in its text, whatever its status block says of them.

Read by line: a line that starts with a rank, or with an id and a rank (`- S1 high: ...`, `| S1 | high | ...`), an id line that ends with one
(`**W1. ...** (wrong)`), and an item under a heading that is a rank (`## High`). A count (`high: 0`), a `none` line and prose are no finding, and neither is
a line in a section that never blocks."""

import re

from .configuration import REAUDIT_OLDER_HEADING
from .configuration.entry_flow import OFF_ENTRY_HEADING
from .configuration.status_marks import BLOCKING_RANKS, STATUS_FENCE

NOT_BLOCKING_HEADINGS = (REAUDIT_OLDER_HEADING, OFF_ENTRY_HEADING)
_RANK = rf"(?:{'|'.join(map(re.escape, BLOCKING_RANKS))})"
_LEAD = r"[\s>*_`#|\[(-]*(?:\d+[.)]\s+)?[*_`\[(]*"
_ID = r"(?P<id>[A-Za-z][\w.-]*\d)(?!\w)"
_EMPTY = r"\W*(?:\d+\W*(?:$|[|,;])|0\b|none\b|nothing\b|$)"
_START_RE = re.compile(
    rf"{_LEAD}(?:{_ID}[\s:.)\]|*`_\u2013\u2014-]*)?(?:severity\W*)?{_RANK}(?:\s*/\s*{_RANK})*\b(?!{_EMPTY})(?=\s*[:|()\]*`]|\s+[\u2013\u2014-]\s|\s+{_RANK}\b)",
    re.I,
)
_END_RE = re.compile(rf"{_LEAD}(?:{_ID}|FAIL\b).*\((?:severity\W*)?{_RANK}(?:[,;:/][^)]*)?\)\W*$", re.I)
_HEADING_RE = re.compile(r"\s*(?:#+\s|\*\*[^*]+\*\*\W*$)")
_RANK_HEADING_RE = re.compile(rf"\W*{_RANK}s?(?:\s*(?:/|,|and)\s*{_RANK}s?)*(?:\s+(?:findings?|items?))?\W*\d*\W*$", re.I)
_ITEM_RE = re.compile(rf"(?:{_LEAD}{_ID}|[-*]\s+)(?!\W*(?:none|nothing|nit|low|info|inherited)\b)", re.I)


def ranked_lines(report: str) -> list[tuple[str, str]]:
    """-> (finding id or "", line) for each line of the text of REPORT, outside the sections that never block, that ranks a finding as blocking."""
    found = []
    aside = under_rank = False
    for line in report.split(f"```{STATUS_FENCE}", 1)[0].splitlines():
        hit = _START_RE.match(line) or _END_RE.match(line)
        if _HEADING_RE.match(line):
            if line.strip().startswith("## "):
                aside = line.strip() in NOT_BLOCKING_HEADINGS
            if _RANK_HEADING_RE.match(line):
                under_rank = True
                continue
            under_rank = under_rank and bool(re.match(_LEAD + _ID, line))
        elif re.match(r"\W*(?:none|nothing)\b", line, re.I):  # `## High`, then `none. S1 of the last audit is fixed:` and its list
            under_rank = False
        if not aside and (hit := hit or (_ITEM_RE.match(line) if under_rank else None)):
            found.append((hit.groupdict().get("id") or "", line.strip()))
    return found
