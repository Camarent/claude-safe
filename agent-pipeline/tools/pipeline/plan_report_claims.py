"""Plan check report claims (warnings): a Done criterion that only the dev report can satisfy (`report-prose:`), and a Done line that states a test fails before the fix (`unverified-claim:`). Both read only the Done lines of a task."""

import os
import re

from .configuration import CRITERION_ID_RE, REPORT_PROSE_PREFIX, REPORT_PROSE_RE, UNVERIFIED_CLAIM_PREFIX, UNVERIFIED_CLAIM_RE
from .task_text import lines
from .util import read_text

_ID_RE = re.compile(CRITERION_ID_RE)
_REPORT_RE = re.compile(REPORT_PROSE_RE)
_UNVERIFIED_RE = re.compile(UNVERIFIED_CLAIM_RE)


def _criteria(value) -> list[tuple[str, str]]:
    """-> (criterion id, criterion text) of a Done VALUE: each `Cn:` label opens one criterion; with no label the whole value is one criterion with id ''. Text before the first label is one criterion with id ''."""
    marks = list(_ID_RE.finditer(value))
    if not marks:
        return [("", value)]
    ends = [m.start() for m in marks[1:]] + [len(value)]
    head = value[: marks[0].start()].strip()
    labeled = [(m[1], value[m.end() : end].strip()) for m, end in zip(marks, ends, strict=True)]
    return ([("", head)] if head else []) + labeled


def report_prose_criteria(text) -> list[tuple[str, str]]:
    """-> (criterion id, criterion text) of each Done criterion of TEXT that only the dev report can satisfy (REPORT_PROSE_RE); the id is '' when the Done line has no `Cn:` label."""
    return [(cid, body) for _, value in lines(text, "Done") for cid, body in _criteria(value) if _REPORT_RE.search(body)]


def _prose_list(found) -> str:
    """-> the criteria of FOUND as `Cn: text` (or the bare text when the Done line has no label), joined by `; `."""
    return "; ".join(f"{cid}: {body}" if cid else body for cid, body in found)


def dev_report_prose_note(text) -> str:
    """-> the dev brief sentence naming TEXT's report-prose criteria and saying to write that text in the report body; '' when there are none."""
    found = report_prose_criteria(text)
    if not found:
        return ""
    return f" Done criteria of this task that the dev report text meets: {_prose_list(found)}. Write that text in the report body below the VERDICT line."


def review_report_prose_note(text) -> str:
    """-> the reviewer brief sentence naming TEXT's report-prose criteria: a missing description is a nit, never a FAIL on its own; '' when there are none."""
    found = report_prose_criteria(text)
    if not found:
        return ""
    return (
        f" Done criteria of this task that the dev report text meets: {_prose_list(found)}. "
        "A missing description of these in the report is a nit, never a FAIL on its own; judge code and test criteria as before."
    )


def report_claim_problems(d, ents) -> list[str]:
    """-> one `report-prose:` warning per task of ENTS with a report-prose Done criterion, and one `unverified-claim:` warning per task whose Done line states a test fails before the fix."""
    probs = []
    for e in ents:
        text = read_text(os.path.join(d, e["id"] + ".md"))
        found = report_prose_criteria(text)
        if found:
            named = [cid for cid, _ in found if cid]
            where = f"criteria {', '.join(named)}" if named else "the Done criterion"
            probs.append(
                f"{REPORT_PROSE_PREFIX} {e['id']}: {where} can be met by the dev report text alone: name a command or file the Test line checks instead"
            )
        if any(_UNVERIFIED_RE.search(value) for _, value in lines(text, "Done")):
            probs.append(f"{UNVERIFIED_CLAIM_PREFIX} {e['id']}: its Done states a test fails before the fix: the claim is unverified until someone runs it")
    return probs
