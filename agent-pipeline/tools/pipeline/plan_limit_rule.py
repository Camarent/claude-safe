"""The one task-limit rule of a stage: the text every limit message quotes, with the configured values."""

import os

from .configuration import PHASES_DIR

KEPT_NOTE = "A finished plan is kept: nothing to change for the number alone"  # the end of each message about a shape limit


def is_manual(row) -> bool:
    """-> True for a row of tasks.parse_tasks that is a manual step: a person does it, so it counts toward no task limit."""
    return "manual" in row


def in_phase_dir(d) -> bool:
    """-> True when the stage folder D sits in a phases/ folder (a phase, held to max_tasks only)."""
    return os.path.basename(os.path.dirname(os.path.normpath(d))) == PHASES_DIR


def limit_rule_text(cfg, in_phase) -> str:
    """-> the task-limit rule with the values of CFG (`max_tasks`, `phase_size`). IN_PHASE True: a phase, held to max_tasks; False: a stage outside a phases/ folder, held to phase_size (and to max_tasks)."""
    max_tasks = int(cfg.get("max_tasks") or 0)
    phase_size = int(cfg.get("phase_size") or 0)
    if in_phase:
        return f"a phase may plan at most {max_tasks} tasks not yet started (max_tasks); a stage outside phases/ may plan at most {phase_size} (phase_size)"
    return f"a stage outside phases/ may plan at most {phase_size} tasks not yet started (phase_size); a phase may plan at most {max_tasks} (max_tasks)"
