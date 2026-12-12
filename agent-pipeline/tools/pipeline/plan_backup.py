"""Backup of the root plan files a replan leaves behind: TASKS.md, task-N.md, GAPS.md and the plan review report move into a new numbered folder, so the next plan-init starts clean and the old set stays on disk."""

import os
import shutil

from .configuration import GAPS_FILE, PLAN_BACKUP_DIR, PLAN_REVIEW_REPORT_FILE, TASKS_FILE
from .plan_wave_chain import TASK_FILE_RE

ROOT_PLAN_NAMES = frozenset({TASKS_FILE, GAPS_FILE, PLAN_REVIEW_REPORT_FILE})


def _root_plan_files(feature_dir: str) -> list[str]:
    """Names of the root plan files that sit directly in `feature_dir`, sorted; none when the folder does not exist yet."""
    if not os.path.isdir(feature_dir):
        return []
    return sorted(
        name
        for name in os.listdir(feature_dir)
        if (name in ROOT_PLAN_NAMES or TASK_FILE_RE.fullmatch(name)) and os.path.isfile(os.path.join(feature_dir, name))
    )


def _new_backup_folder(feature_dir: str) -> str:
    """Create and return the next unused numbered folder under the feature's backup dir (never reuses one)."""
    base = os.path.join(feature_dir, PLAN_BACKUP_DIR)
    os.makedirs(base, exist_ok=True)
    n = 1
    while True:
        folder = os.path.join(base, f"{n:02d}")
        try:
            os.mkdir(folder)
            return folder
        except FileExistsError:
            n += 1


def backup_root_plan(feature_dir: str) -> str | None:
    """Move the root plan files of `feature_dir` into a new backup folder; -> that folder, or None when there are none."""
    names = _root_plan_files(feature_dir)
    if not names:
        return None
    folder = _new_backup_folder(feature_dir)
    for name in names:
        shutil.move(os.path.join(feature_dir, name), os.path.join(folder, name))
    return folder
