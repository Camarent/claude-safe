"""Session fields read from a task's report and task file: the ESCALATE reason and the task Type header (pure readers, moved out of steps.py)."""

import os
import re

from .configuration import WORK_DIR
from .plan_files import task_type
from .util import read_text, work_path

ESCALATE_COLON_RE = re.compile(r"^\s*(?:VERDICT:\s*)?ESCALATE:[ \t]*(.*)$", re.MULTILINE)  # `ESCALATE: <reason>`, text after the colon
ESCALATE_BARE_RE = re.compile(r"^\s*VERDICT:[ \t]*ESCALATE[ \t]*(.*)$", re.MULTILINE)  # the verdict line alone; its reason is on the next line
TYPE_HEADER_RE = re.compile(r"(?im)^(?:Type|Kind):")  # the Type header a task file may carry (plan_files.task_type reads its value)


def escalate_reason(text) -> str:
    """-> the first line after the ESCALATE line of a report: the text after its colon, else the next non-empty line; "" when there is no ESCALATE line."""
    text = text or ""
    m = ESCALATE_COLON_RE.search(text) or ESCALATE_BARE_RE.search(text)
    if not m:
        return ""
    lines = [m[1], *text[m.end() :].splitlines()]
    return next((x.strip() for x in lines if x.strip()), "")


def task_type_field(d, stage, tid) -> str:
    """-> the Type header of task TID's task file ("" when the file or the header is absent; plan_files.task_type gives `code` for no header)."""
    text = read_text(work_path(os.path.join(d, WORK_DIR, stage), tid + ".md"))
    return task_type(text) if TYPE_HEADER_RE.search(text) else ""
