"""The forbidden-paths rule (an error): a task whose every Predicted path is forbidden by its own Done or Test lines (`do not edit X`) cannot be done, so the plan is refused. A task with one allowed Predicted path is clean. Reuses the path reading of retry_note."""

import os

from .retry_note import _forbidden, _predicted, _same
from .util import read_text

FORBIDDEN_PREFIX = "forbidden-paths:"


def check_all_forbidden(d, tid, repo) -> list[str]:
    """`forbidden-paths:` errors of task TID in the stage dir D: every Predicted path is named by a negated clause of its Done or Test lines. REPO is the repo the task runs in. A task with no Predicted path gives no error here."""
    text = read_text(os.path.join(d, tid + ".md"))
    predicted = _predicted(text)
    if not predicted:
        return []
    forbidden = _forbidden(text)
    if all(any(_same(p, f) for f in forbidden) for p in predicted):
        return [
            f"{FORBIDDEN_PREFIX} {tid}: every Predicted path ({', '.join(predicted)}) is forbidden by its Done or Test lines: leave one path allowed, or fix the plan"
        ]
    return []
