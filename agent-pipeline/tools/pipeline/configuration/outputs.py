"""The files a session of a second provider may never write, even when its task's Outputs line lists them (protected_output): driver state, plan, task, verdict and report files."""

import importlib
import os
import pkgutil
import re

from .entry_flow import EXAM_FIX_DIFF_FILE, EXAM_RERUN_FILE
from .exam_batches import EXAM_BLOCK_FILE, EXAM_PACK_FILE, EXAM_PART_FILE
from .layout import (
    AUDIT_DIFF_SLICE_NAME,
    AUDIT_FILE_RE,
    FIX_REPORT_NAME,
    SCOPE_FILE_RE,
    TASK_FILE_RE,
    TASKGATES_FILE_RE,
    UNRUN_FILE_NAME,
    VERDICT_FILE_RE,
    VERIFY_RED_LOG,
    WORK_DIR,
)
from .limits import ACCEPTANCE_TIMINGS_LOG
from .red_brief import RED_BRIEF_RE

STATE_NAME_SUFFIXES = ("_FILE", "_LOG", "_NAME", "_MARKER", "_LOCK")  # constant name endings that name a driver state file in a configuration module
NAME_FIELD_RE = r"\{\w+\}"  # a `{field}` placeholder of a file name format constant (FIX_REPORT_NAME, ACCEPTANCE_TIMINGS_LOG)


def _name_re(template) -> str:
    """-> the anchored file name pattern of a format constant: each `{field}` matches any text, the rest matches itself."""
    return "^" + ".*".join(re.escape(part) for part in re.split(NAME_FIELD_RE, template)) + "$"


def _driver_state_file_names() -> dict[str, str]:
    """-> {constant name: bare file name} for every uppercase constant of every configuration module whose name ends in STATE_NAME_SUFFIXES and whose
    value is a bare file name (no slash, no space, no `{` template; template samples are covered by OUTPUT_PROTECTED_RES)."""
    package = importlib.import_module(__package__)
    return {
        attr: value
        for info in pkgutil.iter_modules(package.__path__)
        for module in [importlib.import_module(f"{package.__name__}.{info.name}")]
        for attr, value in vars(module).items()
        if attr.isupper()
        and attr.endswith(STATE_NAME_SUFFIXES)
        and isinstance(value, str)
        and value
        and "/" not in value
        and "{" not in value
        and not any(char.isspace() for char in value)
    }


OUTPUT_EXEMPT_NAMES = (
    ("ENV_REPORT_FILE", "env var name holding a path, not a file name"),
    ("ENV_GUARD_LOG", "env var name holding a path, not a file name"),
    ("ENV_LEAD_LOG", "env var name holding a path, not a file name"),
    ("PROJECT_FILE", "pipeline.json: project settings the dev may edit in the repo"),
    ("GITIGNORE_FILE", ".gitignore: tracked repo file the dev may edit"),
    ("GITATTRIBUTES_FILE", ".gitattributes: tracked repo file the dev may edit"),
    ("CLAUDE_FILE", "CLAUDE.md: project notes file the dev may edit"),
    ("KNIP_CONFIG_FILE", "knip config: tracked repo file the dev may edit"),
    ("FRONT_PKG_FILE", "package.json: tracked repo file the dev may edit"),
    ("AFFECTED_SKIP_FILE", "conftest.py: test support file the dev may edit"),
    ("SQUASH_MSG_FILE", "git's own file in the git dir, not a worktree path"),
    ("COV_GATE_NAME", "gate name, not a file name"),
    ("SERVE_DIR_NAME", "folder name, not a file name"),
    ("DRIVER_CMD_NAME", "command name, not a file name"),
    ("PYTEST_NAME", "test runner name, not a file name"),
    ("RULES_FILE", "AGENTS.md: repo rules file the dev may edit"),
    (
        "AUDIT_HISTORY_NAME",
        "archived stage report in AUDIT_HISTORY_DIR (.audits, gitignored), written by the driver only; a name pattern would match every dashed .md",
    ),
    ("BROWSER_MARKER", "pytest marker name of a browser test, not a file name"),
)  # bare file name constants that are no driver state: name, one-line reason (the guard test checks each)

OUTPUT_PROTECTED_NAMES = tuple(
    sorted({value for name, value in _driver_state_file_names().items() if name not in {n for n, _ in OUTPUT_EXEMPT_NAMES}})
)  # derived from the driver state file constants of the configuration package: a new state file is protected without a list entry
OUTPUT_PROTECTED_RES = (
    TASK_FILE_RE,
    VERDICT_FILE_RE,
    AUDIT_FILE_RE,
    SCOPE_FILE_RE,
    TASKGATES_FILE_RE,
    RED_BRIEF_RE,
    _name_re(ACCEPTANCE_TIMINGS_LOG),
    _name_re(FIX_REPORT_NAME),
    _name_re(AUDIT_DIFF_SLICE_NAME),
    _name_re(UNRUN_FILE_NAME),
    _name_re(VERIFY_RED_LOG),
    _name_re(EXAM_RERUN_FILE),
    _name_re(EXAM_FIX_DIFF_FILE),
    _name_re(EXAM_PACK_FILE),
    _name_re(EXAM_PART_FILE),
    _name_re(EXAM_BLOCK_FILE),
)  # the same, by file name pattern: task files, verdict, audit, scope and task gate reports, the timing and fix report names, the diff slices, the unrun test lists and the red verify log (from their format constants)


def protected_output(real) -> bool:
    """True for a file an agent session of a second provider never writes, even when its task lists it:
    plan, task, driver state, review and verdict files inside the work folder.
    A protected name outside the work folder (a fix notes file under docs) is no driver file."""
    if WORK_DIR not in os.path.normpath(real).split(os.sep)[:-1]:
        return False
    name = os.path.basename(real)
    return name in OUTPUT_PROTECTED_NAMES or any(re.match(pattern, name) for pattern in OUTPUT_PROTECTED_RES)
