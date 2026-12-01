"""plan_check rule: a task whose Predicted paths change a pipeline module that a tool source runs as a script (`tool_cmd("pipeline/<name>.py")`) needs a test that runs that module as a script. Without one the module's script path is never run by the gate (`toolcmd:` warning, names the module)."""

import functools
import os
import re

from .configuration import (
    TOOLCMD_PREFIX,
    TOOLCMD_RE,
    TOOLCMD_SKIP_DIR,
    TOOLCMD_SUBDIR,
    TOOLCMD_TEST_RE,
    TOOLS_DIR,
)
from .plan_check_task import _created_names
from .plan_files import task_paths
from .plan_rules import glob_matches
from .plan_testcmd import TEST_LINE_RE
from .util import read_text


@functools.cache
def tool_cmd_modules(root=TOOLS_DIR) -> frozenset[str]:
    """-> the module paths (`pipeline/<name>.py`) that a tool source under ROOT names in a `tool_cmd(...)` call; the test folders are skipped."""
    found = set()
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != TOOLCMD_SKIP_DIR]
        for f in files:
            if f.endswith(".py"):
                found.update(re.findall(TOOLCMD_RE, read_text(os.path.join(dirpath, f))))
    return frozenset(TOOLCMD_SUBDIR + name for name in found)


def changed_modules(paths, named) -> list[str]:
    """-> the module paths of NAMED that one of PATHS changes: a path equal to the module or ending in `/<module>`."""
    return sorted({mod for p in paths for mod in named if p == mod or p.endswith("/" + mod)})


def _task_tests(repo, paths, text) -> list[str]:
    """-> the test files of a task: its Predicted paths that name a test file, and the test words of its Test: line that glob to a repo file."""
    names = [p for p in paths if re.search(TOOLCMD_TEST_RE, p)]
    m = TEST_LINE_RE.search(text)
    if m:
        names += [rel for w in m[1].replace("`", " ").split() if w.endswith(".py") for rel in glob_matches(repo, w)]
    return names


def _calls(text, mod) -> bool:
    """-> True when TEXT passes MOD (`pipeline/<name>.py`) to tool_cmd: a bare path in a string, comment or assert message does not count."""
    return any(TOOLCMD_SUBDIR + name == mod for name in re.findall(TOOLCMD_RE, text))


def _runs(repo, rel, mod, created) -> bool:
    """-> True when test REL calls tool_cmd on MOD. A test file the tree does not hold yet counts only when the task's Goal/Done asks to add it (a typo'd name does not)."""
    path = os.path.join(repo, rel)
    if not os.path.isfile(path):
        return rel in created
    return _calls(read_text(path), mod)


def check_toolcmd(d, tid, repo, named=None) -> list[str]:
    """`toolcmd:` warning for one task: its Predicted paths change a module that tool_cmd runs as a script, and no test of the task (Predicted test file or Test: word) calls tool_cmd on that module. NAMED defaults to tool_cmd_modules()."""
    paths = task_paths(d, tid)
    mods = changed_modules(paths, tool_cmd_modules() if named is None else named)
    if not mods:
        return []
    text = read_text(os.path.join(d, tid + ".md"))
    tests = _task_tests(repo, paths, text)
    created = _created_names(text)
    return [
        f"{TOOLCMD_PREFIX} {tid}: changes {mod}, which tool_cmd runs as a script, and names no test that runs it: add a test that runs it as a script"
        for mod in mods
        if not any(_runs(repo, rel, mod, created) for rel in tests)
    ]
