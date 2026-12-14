"""stage-init guard: a stage folder that holds a finished stage is refused by name, or moved aside with --archive."""

import os
import time

from . import plan_files as pf
from .cli_wave import _cleanup_done
from .configuration import ORCH_LOG


def finished_stage(d) -> bool:
    """-> True when the folder `d` holds the plan of a finished stage: a TASKS.md and a cleanup DONE report (the stage detector of cli_wave)."""
    tasks_file = pf.tasks_path(d)
    return os.path.exists(tasks_file) and _cleanup_done(os.path.join(d, ORCH_LOG), tasks_file)


def guard(d, archive: bool) -> str | None:
    """-> None when `d` is not a finished stage. A finished stage: raises PlanError unless `archive`, which moves the folder aside and -> its new path."""
    if not finished_stage(d):
        return None
    if not archive:
        raise pf.PlanError(f"{d} holds a finished stage (cleanup done): pick a new --stage name, or rerun with --archive to move the folder to a dated sibling")
    return pf.archive_stage_dir(d, time.strftime("%Y%m%d-%H%M%S", time.gmtime()))
