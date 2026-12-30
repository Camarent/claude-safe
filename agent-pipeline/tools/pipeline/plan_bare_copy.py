"""Bare-copy advisories for plan_check, both under the `bare-copy:` kind family. `bare-copy:` names a task that adds a new test file whose Test or Done reads repo files (settings, scripts, docs, agent prompts) while the foreign-repo test file is not in its Predicted paths: that test runs in a bare copy, so it fails there. `agent-cap:` names a task that adds a new agent prompt markdown file without the agent caps test in its Predicted paths. Both are advisory; a new file counts when its Predicted path is not tracked at HEAD."""

import os
import re

from . import gitx, task_text
from .configuration import (
    AGENT_CAP_TEST,
    AGENT_PROMPTS_DIR,
    FOREIGN_REPO_TEST,
    HEAD_REF,
    LS_TREE_ARGS,
    REPO_READ_RE,
    TEST_NAME_RE,
)
from .plan_files import paths_in
from .util import read_text

BARE_COPY_KIND = "bare-copy"  # advisory prefix: a new test reads repo files and does not list the foreign-repo test
AGENT_CAP_KIND = "agent-cap"  # advisory prefix: a new agent prompt does not list the agent caps test
AGENT_PROMPT_EXT = ".md"  # an agent prompt is a markdown file
BARE_TEST_FIELDS = ("Test", "Done")  # the task fields a new test's file reads are named in
_REPO_READ_RE = re.compile(REPO_READ_RE)  # a Test or Done text with one of these marks reads a file only claude-safe has


def _tracked_at_head(repo, path):
    """True when PATH is in the HEAD tree of REPO; False when it is new, or when git has no HEAD yet."""
    return bool((gitx.try_out(repo, *LS_TREE_ARGS, HEAD_REF, "--", path) or "").strip())


def _new_test_paths(repo, predicted):
    """-> the Predicted paths that are new test files: a test file name and not tracked at HEAD."""
    return [p for p in predicted if p.endswith(".py") and re.search(TEST_NAME_RE, os.path.basename(p)) and not _tracked_at_head(repo, p)]


def _new_agent_prompts(repo, predicted):
    """-> the Predicted paths that are new agent prompt markdown files under the agents folder."""
    return [p for p in predicted if p.startswith(AGENT_PROMPTS_DIR) and p.endswith(AGENT_PROMPT_EXT) and not _tracked_at_head(repo, p)]


def _reads_repo_files(text):
    """True when a Test or Done field of TEXT has a repo-file mark (REPO_READ_RE)."""
    return any(_REPO_READ_RE.search(value) for name in BARE_TEST_FIELDS for value in task_text.field(text, name))


def _bare_copy_line(tid, text, predicted, repo):
    """-> the `bare-copy:` advisory of one task, or None when it has no new test that reads repo files, it lists the foreign-repo test, or REPO has no such
    test (another project)."""
    if FOREIGN_REPO_TEST in predicted or not os.path.isfile(os.path.join(repo, FOREIGN_REPO_TEST)):
        return None
    new_tests = _new_test_paths(repo, predicted)
    if not new_tests or not _reads_repo_files(text):
        return None
    return f"{BARE_COPY_KIND}: {tid} adds {', '.join(new_tests)} that reads repo files in Test or Done; list {FOREIGN_REPO_TEST} in Predicted paths (it fails in a bare copy)"


def _agent_cap_line(tid, predicted, repo):
    """-> the `agent-cap:` advisory of one task, or None when it adds no agent prompt lists the agent caps test, or REPO has no such test (another project)."""
    if AGENT_CAP_TEST in predicted or not os.path.isfile(os.path.join(repo, AGENT_CAP_TEST)):
        return None
    prompts = _new_agent_prompts(repo, predicted)
    if not prompts:
        return None
    return f"{AGENT_CAP_KIND}: {tid} adds agent prompt {', '.join(prompts)} with no cap; list {AGENT_CAP_TEST} in Predicted paths"


def bare_copy_problems(d, ents, repo) -> list[str]:
    """-> the advisories (`bare-copy:`, `agent-cap:`) of every task in ENTS read from task folder D; one line per finding, [] when none."""
    out: list[str] = []
    for e in ents:
        text = read_text(os.path.join(d, e["id"] + ".md"))
        predicted = paths_in(text)
        out.extend(line for line in (_bare_copy_line(e["id"], text, predicted, repo), _agent_cap_line(e["id"], predicted, repo)) if line)
    return out
