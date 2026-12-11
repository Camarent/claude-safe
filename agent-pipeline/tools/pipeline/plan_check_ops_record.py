"""plan.py check, per-task part: a docs-only task whose title or Goal is a lead's manual observation. Such a record is an ops step (ops-N), not a dev task. plan_check_stage mounts check_ops_record."""

import os
import re

from . import gitx, task_text
from .configuration import OPS_DOCS_PREFIX, OPS_RECORD_WORDS
from .plan_files import paths_in
from .util import read_text

OPS_RECORD_RE = re.compile(r"(?i)\b(?:" + "|".join(map(re.escape, sorted(OPS_RECORD_WORDS, key=len, reverse=True))) + r")\b")


def _tracked(repo, path) -> bool:
    """True when git lists PATH in the index of REPO."""
    return bool(gitx.try_out(repo, "ls-files", "--", path))


def check_ops_record(d, tid, repo) -> list[str]:
    """Problems for one task file: its only outputs are tracked files under the docs dir and its title or Goal names a manual observation by the lead."""
    text = read_text(os.path.join(d, tid + ".md"))
    paths = [p.rstrip("/") for p in paths_in(text)]
    if not paths or not all(p.startswith(OPS_DOCS_PREFIX) and _tracked(repo, p) for p in paths):
        return []
    heads = [line for line in text.splitlines() if line.startswith("# ")]
    goal = [value for _, value in task_text.lines(text, "Goal")]
    hit = OPS_RECORD_RE.search(" ".join(heads + goal))
    if not hit:
        return []
    return [f"{tid}: docs-only task records a lead observation (`{hit[0]}`) in {paths[0]}; put it in an ops-N step, not a dev task"]
