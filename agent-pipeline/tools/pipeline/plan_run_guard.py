"""cs-plan run and an existing feature folder: refuse a folder that already holds a job unless --reuse, and move the reports of an earlier run into old-run."""

import os

from .backlog_file import backlog_store
from .configuration import BACKLOG_FEATURE_KIND, OLD_RUN_DIR, OLD_RUN_NAME_FORMAT, PHASES_DIR, PLAN_FILE, REPORTS_DIR, REUSE_OPT, TASKS_FILE
from .plan_files import feature_dir
from .prompt_move import move_prompt_notes


def holds_job(d: str) -> bool:
    """-> True when `d` holds a plan file, a tasks file, a phases folder or a non-empty reports folder. Input files (feedback, prompt) do not count."""
    if any(os.path.exists(os.path.join(d, name)) for name in (PLAN_FILE, TASKS_FILE, PHASES_DIR)):
        return True
    reports = os.path.join(d, REPORTS_DIR)
    return os.path.isdir(reports) and bool(os.listdir(reports))


def refusal(d: str) -> str | None:
    """-> None when `d` holds no job (missing, input files only, or an empty reports folder). Else -> the message cmd_run prints: the folder, and the option that runs it again."""
    if not holds_job(d):
        return None
    return f"{d} already holds a job (plan, tasks, phases or reports): pass {REUSE_OPT} to run it again"


def run_refusal(a) -> str | None:
    """-> the refusal of cs-plan run for the args `a`: none for a dry run or with --reuse, else the refusal of its feature folder."""
    if a.dry_run or a.reuse:
        return None
    return refusal(feature_dir(a))


def queued_briefs(d: str) -> frozenset[str]:
    """-> the src paths of the open feature entries of the project's backlog file (the briefs still queued, repo-relative)."""
    store = backlog_store(d, os.environ)
    return frozenset(src for e in store.entries() if e.kind == BACKLOG_FEATURE_KIND for src in e.src)


def move_earlier_run_files(a) -> None:
    """Move the batch prompt notes of the project into their work folders (printed old and new path), except the briefs of open feature entries, then the entries of the feature's reports dir into a new old-run folder; nothing is deleted. A missing or empty dir does nothing."""
    for line in move_prompt_notes(a.dir, a.prompt_file, queued_briefs(a.dir)):
        print(line)
    reports = os.path.join(feature_dir(a), REPORTS_DIR)
    if not os.path.isdir(reports) or not os.listdir(reports):
        return
    old = os.path.join(feature_dir(a), OLD_RUN_DIR)
    n = 2
    while os.path.exists(old):
        old = os.path.join(feature_dir(a), OLD_RUN_NAME_FORMAT.format(base=OLD_RUN_DIR, n=n))
        n += 1
    dest = os.path.join(old, REPORTS_DIR)
    os.makedirs(dest)
    for name in os.listdir(reports):
        os.replace(os.path.join(reports, name), os.path.join(dest, name))
