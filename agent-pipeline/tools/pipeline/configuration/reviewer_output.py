"""Line-start patterns of the lines a reviewer writes into its reply: a worker that copies them into a stage record must not publish them (pr_body)."""

import re
from typing import NamedTuple


class ReviewerLinePatterns(NamedTuple):
    """One pattern per reviewer line kind: the verdict, the report id, a spec conflict and the counts line. Each is matched at the start of a stripped line."""

    verdict: re.Pattern[str]
    report: re.Pattern[str]
    spec_conflict: re.Pattern[str]
    counts: re.Pattern[str]


# Markup a reviewer may wrap a line in: emphasis characters anywhere, and a run of leading list or quote markers (`- `, `* `, `1. `, `> `, also mixed: `- > **1. `). Removed from a copy of the line before REVIEWER_LINES match it. The leading run is tried first: a `*` that opens it is part of the run, not a lone emphasis character.
REVIEWER_LINE_MARKUP = re.compile(r"^(?:[\s*_`]*(?:[-+>]|\d+[.)])(?=\s))+|[*_`]")

REVIEWER_LINES = ReviewerLinePatterns(
    verdict=re.compile(r"VERDICT:"),
    report=re.compile(r"REPORT [\w-]+"),  # the report id of the reviewer line, e.g. `REPORT a200 files changed`
    spec_conflict=re.compile(r"SPEC-CONFLICT:"),
    counts=re.compile(r"wrong \d+, risky \d+, nit \d+"),  # the reviewer counts line, rubric of agents/reviewer.md
)
