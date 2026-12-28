"""plan.py check, per-task part: filing-only Done lines.

A Done line that says the task edits no tracked file must not sit on a task whose Predicted paths name a tracked file. Paths under WORK_DIR are scratch
output and do not count. The phrases live in configuration FILING_ONLY_PHRASES. Only Done fields are read.
"""

import os
import re

from . import task_text
from .configuration import FILING_ONLY_PHRASES, FILING_PREFIX, WORK_DIR
from .plan_check_task import in_work_root
from .plan_files import task_paths
from .util import read_text


def _tracked_side(d, p) -> bool:
    """True when predicted path P lies outside WORK_DIR: a relative path whose first part is not WORK_DIR, or an absolute path not under the work root."""
    if os.path.isabs(p):
        return not in_work_root(d, p)
    return os.path.normpath(p).split(os.sep)[0] != WORK_DIR


def filing_path_problems(d, tid) -> list[str]:
    """-> one `filing-paths:` error for task TID when a Done line says it edits no tracked file and a Predicted path lies outside WORK_DIR."""
    text = read_text(os.path.join(d, tid + ".md"))
    done = task_text.field_block(text, "Done")
    if not any(re.search(phrase, line, re.IGNORECASE) for line in done for phrase in FILING_ONLY_PHRASES):
        return []
    tracked = [p for p in task_paths(d, tid) if _tracked_side(d, p)]
    if not tracked:
        return []
    return [
        f"{FILING_PREFIX} {tid}: its Done says it edits no tracked file but its Predicted paths {', '.join(tracked)} are tracked: drop the phrase or the paths"
    ]
