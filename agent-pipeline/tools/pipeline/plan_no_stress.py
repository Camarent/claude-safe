"""The no-stress rule (an error): a task's Done line asks for a run under artificial CPU stress (a load generator, a CPU burner, a busy loop). A Done line that forbids the stress (`no busy loops`, `build a guard against busy loops`) is no request, so it passes."""

import os
import re

from .configuration import STRESS_DONE_RE, STRESS_NEG_RE, STRESS_NEG_WORDS, STRESS_PREFIX
from .task_text import lines
from .util import read_text

_DONE_RE = re.compile(STRESS_DONE_RE)
_NEG_RE = re.compile(STRESS_NEG_RE)


def _asks_stress(value) -> bool:
    """-> True when the Done line VALUE has a stress phrase with no forbidding word among the STRESS_NEG_WORDS words before it."""
    for m in _DONE_RE.finditer(value):
        before = " ".join(value[: m.start()].split()[-STRESS_NEG_WORDS:])
        if not _NEG_RE.search(before):
            return True
    return False


def stress_problems(d, ents) -> list[str]:
    """-> one `stress:` error per task of ENTS whose Done line asks for a run under artificial CPU stress."""
    probs = []
    for e in ents:
        text = read_text(os.path.join(d, e["id"] + ".md"))
        if any(_asks_stress(value) for _, value in lines(text, "Done")):
            probs.append(f"{STRESS_PREFIX} {e['id']}: its Done asks for a run under artificial CPU stress: drop the stress phrase from the Done")
    return probs
