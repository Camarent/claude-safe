"""plan_check rule: a route task whose Test: line runs the openapi pin before the task that regenerates the spec."""

import os
import re

from .configuration import (
    OPENAPI_PIN_DESELECT_RE,
    OPENAPI_PIN_PREFIX,
    OPENAPI_PIN_ROUTE_RE,
    openapi_pin,
    project,
)
from .plan_rules_gates import transitive_deps
from .plan_testcmd import TEST_LINE_RE, test_values
from .util import read_text


def _task_text(d, tid) -> str:
    """-> the task file text without its Test: line (the pin path itself must not count as a regeneration marker)."""
    return re.sub(TEST_LINE_RE, "", read_text(os.path.join(d, tid + ".md")))


def _runs_pin(text, pin_test) -> bool:
    """True when a Test: line names PIN_TEST and no `--deselect` takes it out again (each Test: line is judged on its own)."""
    return any(pin_test in re.sub(OPENAPI_PIN_DESELECT_RE, " ", value.replace("`", " ")) for value in test_values(text))


def check_openapi_pin(d, e, ents, workspace) -> list[str]:
    """`openapi-pin:` error for one task E (an entry of ENTS, with `id` and `depends`): it adds an API route, its Test: line runs the pin test of the project's `openapi_pin` setting, and no task it depends on, directly or through others, carries the regenerating marker text. Off when the setting is absent or empty."""
    pin = openapi_pin(project(workspace))
    if pin is None:
        return []
    raw = read_text(os.path.join(d, e["id"] + ".md"))
    prose = _task_text(d, e["id"])
    if pin["marker"] in prose or not re.search(OPENAPI_PIN_ROUTE_RE, prose) or not _runs_pin(raw, pin["test"]):
        return []
    held = transitive_deps(ents, e["id"])
    if any(pin["marker"] in _task_text(d, x["id"]) for x in ents if x["id"] in held):
        return []
    return [
        f"{OPENAPI_PIN_PREFIX} {e['id']}: adds an API route and its Test runs the pin `{pin['test']}` without depending on any task with `{pin['marker']}` (the regeneration): give the regeneration to a script step after each route task, or deselect the pin in the Test line"
    ]
