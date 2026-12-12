"""Auto-fix of a stage's `Test:` lines whose runner is missing at HEAD, or that is a bare `bash -c`.

`fixed_test_line` is the rule; `autofix_stage` applies it to a stage folder through an injected edit callable.
Not wired into `plan run` here: the plan-run wiring calls `autofix_stage`.
"""

import os
import re

from . import gitx, task_text
from .configuration import TASK_FILE_RE, project
from .linkguard import ERRORS, PATHSPEC_LITERAL
from .plan_testcmd import test_command_hint
from .util import read_text

QRUN_LAUNCHER = "cs-qrun --"  # the launcher prefix every Test command runs under
BASH_C = "bash -c "  # a bare shell line: it must run under the launcher
PYTEST_MODULE = ["-m", "pytest"]  # `python -m pytest` after a runner path: the test command hint already names pytest
TEST_FIELD_RE = re.compile(r"Test:[ \t]*")  # the `Test:` field name at the start of a line, when the line carries one


def fixed_test_line(line, cfg, exists_at_head):
    """-> (line, reason): LINE with its Test command fixed, and the reason; (line, "") when no fix applies.

    A runner path (a word with `/`) absent at HEAD, as `.venv/bin/python -m pytest`, becomes the project's
    `test_command_hint(cfg)`. A bare `bash -c <str>` gets the launcher prefix. An optional `Test:` prefix is kept.
    No hint for the project: a runner path is left as it is.
    """
    text = line.strip()
    field = TEST_FIELD_RE.match(text)
    head, body = (field[0], text[field.end() :]) if field else ("", text)
    if body.startswith(BASH_C):
        return f"{head}{QRUN_LAUNCHER} {body}", "bare bash -c runs outside the launcher"
    if not body.startswith(QRUN_LAUNCHER + " "):
        return line, ""
    words = body[len(QRUN_LAUNCHER) :].split(maxsplit=1)
    if not words or "/" not in words[0] or exists_at_head(words[0]):
        return line, ""
    hint = test_command_hint(cfg)
    if not hint:
        return line, ""
    args = words[1].split() if len(words) > 1 else []
    if args[:2] == PYTEST_MODULE:
        args = args[2:]
    fixed = f"{head}{QRUN_LAUNCHER} {hint} {' '.join(args)}".rstrip()
    return fixed, f"runner {words[0]} is missing at HEAD"


def head_path_exists(repo):
    """-> callable(path) -> bool: True when HEAD of REPO has PATH. A git that cannot answer: False."""

    def exists(path):
        try:
            return gitx.try_out(repo, PATHSPEC_LITERAL, "cat-file", "-e", f"HEAD:{path}") is not None
        except ERRORS:
            return False

    return exists


def autofix_stage(d, repo, edit):
    """-> ids of the tasks of stage folder D whose Test lines were fixed, in file order.

    EDIT(task_id, values) gets the full new list of Test values of a task, only when one of its values changed.
    A second run finds nothing to fix, so it calls EDIT never.
    """
    cfg = project(repo)
    exists = head_path_exists(repo)
    fixed_ids = []
    for name in sorted(os.listdir(d)):
        if not re.match(TASK_FILE_RE, name):
            continue
        values = task_text.field(read_text(os.path.join(d, name)), "Test")
        new_values = [fixed_test_line(value, cfg, exists)[0] for value in values]
        if new_values != values:
            edit(name[: -len(".md")], new_values)
            fixed_ids.append(name[: -len(".md")])
    return fixed_ids
