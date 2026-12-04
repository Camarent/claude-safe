"""plan_check rule: a task that edits a CI workflow file may drop or rename a check the project requires (the `required_checks` setting)."""

import os
import re

from .configuration import (
    CI_JOB_ID_RE,
    CI_JOB_MATRIX_RE,
    CI_JOB_NAME_RE,
    CI_JOBS_KEY_RE,
    CI_MATRIX_RE,
    CI_WORKFLOW_RE,
    REQUIRED_CHECKS_KEY,
    REQUIRED_CHECKS_WARN_PREFIX,
    project,
)
from .plan_files import paths_in
from .util import read_text


def _required_names(cfg) -> list[str]:
    """-> the non-empty check names of cfg `required_checks`; a malformed value (not a list, or non-string entries) gives none."""
    raw = cfg.get(REQUIRED_CHECKS_KEY)
    if not isinstance(raw, list):
        return []
    return [name for name in raw if isinstance(name, str) and name.strip()]


def _named_in(name, text) -> bool:
    """-> True when `name` occurs in `text` as a whole word (not inside `pytest` or `linter`)."""
    return re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text) is not None


def _job_blocks(text) -> dict[str, list[str]]:
    """-> job id -> the lines of its block under the `jobs:` key of a CI workflow text."""
    blocks: dict[str, list[str]] = {}
    in_jobs = False
    job = None
    for line in text.splitlines():
        if re.match(CI_JOBS_KEY_RE, line):
            in_jobs = True
            continue
        if line and not line[0].isspace():
            in_jobs = False  # a new top-level key ends the jobs block
        if not in_jobs:
            continue
        found = re.match(CI_JOB_ID_RE, line)
        if found:
            job = found.group(1)
            blocks[job] = []
        elif job is not None:
            blocks[job].append(line)
    return blocks


def _produced_by(job, lines) -> set[str]:
    """-> the check names one job produces: its job id and its `name:` value."""
    names = {job}
    for line in lines:
        found = re.match(CI_JOB_NAME_RE, line)
        if found and found.group(1):
            names.add(found.group(1))
    return names


def _holds_matrix(lines) -> bool:
    """-> True when a job block holds a `matrix:` key."""
    return any(re.match(CI_JOB_MATRIX_RE, line) for line in lines)


def check_required_checks(d, tid, repo, workspace) -> list[str]:
    """`required-checks:` warning for one task: a Predicted path is a CI workflow in REPO that produces a required check name (a job id or job `name:` value), and either the task text changes a matrix value of the job that produces it or the task text does not name that check. Warns only; never an error. Off when the setting is empty. Approximation: the check reads the workflow as it is before the edit (the only copy it can read), so a task that does not name a check warns even when the edit keeps that check's job."""
    names = _required_names(project(workspace))
    if not names:
        return []
    text = read_text(os.path.join(d, tid + ".md"))
    workflows = [p for p in paths_in(text) if re.search(CI_WORKFLOW_RE, p)]
    matrix_text = re.search(CI_MATRIX_RE, text) is not None
    out = []
    for wf in workflows:
        blocks = _job_blocks(read_text(os.path.join(repo, wf)))
        for name in names:
            producers = [job for job, lines in blocks.items() if name in _produced_by(job, lines)]
            if not producers:
                continue
            matrix_change = matrix_text and any(_holds_matrix(blocks[job]) for job in producers)
            if _named_in(name, text) and not matrix_change:
                continue
            reason = "changes a matrix value" if matrix_change else "does not name it"
            out.append(
                f"{REQUIRED_CHECKS_WARN_PREFIX} {tid}: {wf} produces the required check `{name}` (pipeline.json `{REQUIRED_CHECKS_KEY}`) and the task {reason}: keep the check name, or name it in the task"
            )
    return out
