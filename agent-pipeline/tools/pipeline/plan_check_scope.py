"""plan.py check, per-task part: a task whose Done line bans touching tests while its Goal or another Done line asks to change them is contradictory. check_done_scope returns one `test-scope:` error per such task; the phrases live in configuration TEST_SCOPE."""

import os
import re

from . import task_text
from .configuration import CLEANUP_TASK_RES, DOCS_LINKS_CMD_KEY, EXIT_CLAUSE, TEST_SCOPE, project
from .util import read_text


def _matches(patterns, text) -> bool:
    """True when any of PATTERNS matches TEXT, ignoring case."""
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns)


def check_cleanup_test(d, tid, repo) -> list[str]:
    """`cleanup-test:` error when the title or Goal of a task names cleanup, dead code or stale and no Test line runs the project's docs link check (`docs_links_cmd`); a project with no such command gets no error."""
    docs_cmd = project(repo).get(DOCS_LINKS_CMD_KEY)
    if not docs_cmd:
        return []
    text = read_text(os.path.join(d, tid + ".md"))
    title = next((ln for ln in text.splitlines() if ln.startswith("# ")), "")
    goals = [value for _, value in task_text.lines(text, "Goal")]
    if not any(_matches(CLEANUP_TASK_RES, value) for value in [title, *goals]):
        return []
    if any(docs_cmd in value for _, value in task_text.lines(text, "Test")):
        return []
    return [f"cleanup-test: {tid}: cleanup task has no Test line running the docs link check (`{docs_cmd}`)"]


def check_done_scope(d, tid) -> list[str]:
    """`test-scope:` error when a Done line forbids touching tests and a Goal or other Done line asks to remove, delete or edit them."""
    text = read_text(os.path.join(d, tid + ".md"))
    bans = [value for _, value in task_text.lines(text, "Done") if _matches(TEST_SCOPE.forbid, value)]
    if not bans:
        return []
    asks = [value for _, value in task_text.lines(text, "Goal", "Done") if not _matches(TEST_SCOPE.forbid, value) and _matches(TEST_SCOPE.ask, value)]
    if not asks:
        return []
    return [f"test-scope: {tid}: Done bans touching tests ({bans[0]}) while a Goal or Done line asks to change them ({asks[0]}); keep one of the two"]


def check_exit_clause(d, tid) -> list[str]:
    """`exit-clause:` warning when a Done clause asks exit 0 of every step and the task also names a prepare-repo check,
    which exits 1 on a repo that is not prepared yet."""
    text = read_text(os.path.join(d, tid + ".md"))
    step = re.search(EXIT_CLAUSE.exits_nonzero, text, re.IGNORECASE)
    clauses = [m[0] for line in task_text.done_block(text) for m in re.finditer(EXIT_CLAUSE.all_zero, line, re.IGNORECASE)]
    strict = [c for c in clauses if not _matches((EXIT_CLAUSE.excepted,), c)]
    if not step or not strict:
        return []
    return [f"exit-clause: {tid}: Done asks `{strict[0]}`, but `{step[0]}` exits 1 on an unprepared repo; name that step as the exception with its exit code"]
