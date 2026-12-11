"""Path-dependence scan of the test files a task changed (path_dependent_tests): a test that asserts on a worktree path or task id
(`task-N`, `/job/`) passes only in one checkout, so it breaks in every other. Found by AST, not a line regex: a plain data string that
holds the same text and is not an assert argument is not a finding. `path_dependent_tests` never raises."""

import ast
import os
import re

from .configuration import JOB_BRANCH_PREFIX
from .gitx import try_run

TEST_PREFIX = "test_"
TEST_SUFFIX = ".py"
ASSERT_METHODS = frozenset({"assertIn", "assertEqual", "assertNotIn", "assert"})
PATH_DEPENDENT = re.compile(r"task-\d+|/job/")
JOB_TASK_ID = re.compile(r"(task-\d+)(?:-\d+)?$")  # the job's own id at the end of a job branch name; the trailing -N is a retry suffix


def _changed_tests(cwd, base):
    """Changed test_*.py files vs base (existing files only), sorted -> list of relative paths; [] when git fails."""
    r = try_run(cwd, "diff", "--name-only", "--diff-filter=d", base)
    if r is None or r.returncode != 0:
        return []
    names = [n for n in r.stdout.splitlines() if os.path.basename(n).startswith(TEST_PREFIX) and n.endswith(TEST_SUFFIX)]
    return sorted(n for n in names if os.path.isfile(os.path.join(cwd, n)))


def _literals(node):
    """String constants inside an assert node (an ast.Assert or an assert-method call), with their line numbers."""
    return [(n.lineno, n.value) for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _is_assert_method(call):
    """True for a call of an assert method on an object: self.assertIn(...)."""
    return isinstance(call.func, ast.Attribute) and call.func.attr in ASSERT_METHODS


def _asserts(tree):
    """Every assert node of the module: the statement `assert x` and calls to the assert methods (self.assertIn(...))."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert) or (isinstance(node, ast.Call) and _is_assert_method(node)):
            yield node


def _fixture_strings(tree):
    """String constants of the module outside every assert node: the test's own data (fixture step ids, paths)."""
    in_assert = {id(n) for node in _asserts(tree) for n in ast.walk(node)}
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in in_assert]


def _is_fixture_step_id(match, fixture):
    """True when a `task-N` match also occurs in a fixture string as the whole id (task-1 is not task-10); `/job/` never counts."""
    if not match.startswith("task-"):
        return False
    pattern = re.compile(re.escape(match) + r"(?!\d)")
    return any(pattern.search(s) for s in fixture)


def _job_task_id(cwd):
    """None when cwd is not on a job branch; else the job's own `task-N` (the branch tail, a retry suffix `-2` dropped), "" when none."""
    r = try_run(cwd, "symbolic-ref", "--short", "-q", "HEAD")
    if r is None or r.returncode != 0 or not r.stdout.startswith(JOB_BRANCH_PREFIX):
        return None
    m = JOB_TASK_ID.search(r.stdout.strip())
    return m.group(1) if m else ""


def _is_flagged(match, fixture, own_id):
    """True when a PATH_DEPENDENT match is a finding. On a job branch (own_id is a str) only the job's own id and `/job/` count;
    off a job branch (own_id None) every match that is no fixture step id counts."""
    if own_id is None:
        return not _is_fixture_step_id(match, fixture)
    return match == "/job/" or (bool(own_id) and match == own_id)


def _file_findings(path, name, own_id):
    """`name:line: ...` for each assert in the file at path whose string literal holds a flagged PATH_DEPENDENT match (see _is_flagged); unreadable file -> []."""
    try:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=name)
    except (OSError, SyntaxError, ValueError):
        return []
    fixture = _fixture_strings(tree)
    out = []
    for node in _asserts(tree):
        for lineno, text in _literals(node):
            m = next((m for m in PATH_DEPENDENT.finditer(text) if _is_flagged(m.group(0), fixture, own_id)), None)
            if m:
                out.append(
                    f"{name}:{node.lineno}: assert on path-dependent text {m.group(0)!r} (line {lineno}); "
                    "bind the value to a named constant, or use a relative or fixed value"
                )
                break
    return out


def path_dependent_tests(cwd, base) -> list[str]:
    """Path-dependent asserts in the test files changed vs base in the repo cwd -> `path:line: ...` lines, [] when none."""
    own_id = _job_task_id(cwd)
    findings = []
    for name in _changed_tests(cwd, base):
        findings.extend(_file_findings(os.path.join(cwd, name), name, own_id))
    return findings
