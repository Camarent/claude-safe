"""plan.py check, per-task part: the affected-pin warnings. A test file that pins a name or Outputs path the task adds, and no Test: or Affected tests: word runs it; a task that adds a `--flag` and names no test that builds its args. pipeline.plan_check_task re-exports these names."""

import fnmatch
import os
import re
from collections.abc import Iterator
from pathlib import Path

from . import task_text
from .configuration import PLAN_TEST_SCAN_SKIP_DIRS, SCOPE_TEST_RE
from .plan_files import task_affected_tests, task_outputs
from .util import read_text

TEST_FILE_RE = re.compile(SCOPE_TEST_RE)
SKIP_DIRS = PLAN_TEST_SCAN_SKIP_DIRS  # kept as a name: plan_check re-exports it


AFFECTED_PIN_CAP = 5  # most `affected-pin:` warnings one task gets
CLI_ADD_RE = re.compile(r"\b(?:add|new)\b[^.;\n]*?(--[a-z][\w-]*)", re.IGNORECASE)


def test_files(repo) -> Iterator[tuple[str, str]]:
    """Yield (path, rel) of each test file under REPO (the SCOPE_TEST_RE names), the plan's skip dirs left out."""
    for root, dirs, files in os.walk(repo):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            rel = os.path.relpath(os.path.join(root, f), repo)
            if TEST_FILE_RE.search(rel):
                yield os.path.join(root, f), rel


def runs_test(rel, tokens) -> bool:
    """True when a Test:/Affected tests: word TOKENS runs the file REL: its path, its bare name, or a glob that matches it."""
    base = os.path.basename(rel)
    return any(t in (rel, base) or ("*" in t and (fnmatch.fnmatch(rel, t) or fnmatch.fnmatch(base, t))) for t in tokens)


def pin_names(text) -> set[str]:
    """Names a task adds: Outputs basenames plus new plain names (no `/`, no extension) its Goal:/Done: lines create."""
    names = {os.path.basename(p) for p in task_outputs(text)}
    return names | {n for n in created_names(text) if "/" not in n and "." not in n}


def test_pin_warnings(repo, names, tokens, tid) -> list[str]:
    """`affected-pin:` warnings for each test file that pins a NAME but is run by no Test:/Affected tests: TOKEN."""
    probs = []
    rx = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(names))) + r")\b")
    for path, rel in test_files(repo):
        if runs_test(rel, tokens):
            continue
        try:
            hit = rx.search(Path(path).read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
        if hit:
            probs.append(
                f"affected-pin: {tid}: test {rel} pins `{hit[0]}` but no Test: or Affected tests: line runs it (run it, or name it under Affected tests)"
            )
        if len(probs) >= AFFECTED_PIN_CAP:
            break
    return probs


def cli_pin_warning(text, affected, tid) -> list[str]:
    """The `affected-pin:` warning when Goal:/Done: adds a `--flag` and Affected tests: names no test file that builds the args namespace."""
    goal = " ".join(value for _, value in task_text.lines(text, "Goal", "Done"))
    flag = CLI_ADD_RE.search(goal)
    if flag and not any(TEST_FILE_RE.search(w) for w in affected):
        return [f"affected-pin: {tid}: adds CLI argument {flag[1]} but names no test under Affected tests: that builds its args namespace"]
    return []


def check_affected_pins(d, tid, repo) -> list[str]:
    """`affected-pin:` warnings (never fail a check): a test file names an Outputs path or a name the task adds, and no Test: or Affected tests: word runs that file; or the task adds a `--flag` and names no test file under Affected tests: that builds its args namespace."""
    text = read_text(os.path.join(d, tid + ".md"))
    affected = task_affected_tests(text).replace("`", " ").replace(",", " ").split()
    tokens = [w.strip("\"'()") for w in " ".join(task_text.field(text, "Test")).split() + affected]
    names = pin_names(text)
    probs = test_pin_warnings(repo, names, tokens, tid) if names else []
    return probs + cli_pin_warning(text, affected, tid)


CREATE_RE = re.compile(r"\b(?:add|new|create)\s+(?:(?:a|an|the)\s+)?(`[^`]+`|[\w./-]+)", re.IGNORECASE)


def created_names(text) -> set[str]:
    """Names the Goal:/Done: lines ask to add: a backticked word, or a path-like word (with `/` or an extension)."""
    names = set()
    for _, value in task_text.lines(text, "Goal", "Done"):
        for m in CREATE_RE.finditer(value):
            raw = m.group(1)
            name = raw.strip("`")
            if raw.startswith("`") or "/" in name or re.search(r"\.\w+$", name):
                names.add(name)
    return names
