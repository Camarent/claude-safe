"""vibe_outputs: the work-folder files a vibe dev run may write outside its worktree: the files its task's Outputs line names.

The driver passes them to the pre_tool hook as `output=<path>` (OUTPUT_ARG, repeated); vibe_confine._write_reason asks spelled_refusal and output_allowed.
Plan, task, driver-state and verdict files are never allowed, even when listed (protected_output reads pipeline.configuration.outputs).
"""

import os
import re

from .configuration import OUTPUT_PROTECTED_NAMES, OUTPUT_PROTECTED_RES, WORK_DIR

OUTPUT_ARG = "output="  # the pre-tool hook's named argument carrying one work-folder file the task's Outputs line names: `output=<path>`, repeated


def listed_output(expanded, real, outputs) -> bool:
    """True when the write REAL is exactly one of OUTPUTS (the task's Outputs files, absolute and normalized). A '..' in the spelled path, or a write that resolves through a symlink to a path not in OUTPUTS, is no match."""
    if ".." in expanded.replace("\\", "/").split("/"):
        return False
    target = os.path.realpath(real)
    return any(target == os.path.normpath(o) for o in outputs)


def spelled_refusal(path, expanded, outputs) -> str:
    """'' unless the relative spelling EXPANDED names a listed output by its work-folder path (`<WORK_DIR>/<stage>/x.md`): the job worktree has no work folder,
    so that write would land in the worktree. Then the refusal text, naming the absolute output path to write instead."""
    if os.path.isabs(expanded):
        return ""
    rel = os.path.normpath(expanded)
    named = next((o for o in outputs if rel.startswith(WORK_DIR + os.sep) and o.endswith(os.sep + rel)), "")
    return f"write {path} names a listed output by a path inside the worktree, which has no work folder; write {named} instead." if named else ""


def output_allowed(expanded, real, outputs) -> bool:
    """True when the write REAL is a listed output that is not protected (no OUTPUTS given: False)."""
    return bool(outputs) and listed_output(expanded, real, outputs) and not protected_output(os.path.realpath(real))


def protected_output(real) -> bool:
    """True for a file the vibe run never writes, even when its task lists it: plan, task, driver state, review and verdict files inside the work folder (pipeline.configuration.outputs). A protected name outside the work folder (a fix notes file under docs) is no driver file."""
    if WORK_DIR not in os.path.normpath(real).split(os.sep)[:-1]:
        return False
    name = os.path.basename(real)
    return name in OUTPUT_PROTECTED_NAMES or any(re.match(pattern, name) for pattern in OUTPUT_PROTECTED_RES)


def outputs_arg(argv) -> list[str]:
    """The absolute output paths named by each `output=<path>` in ARGV[4:] (empty names skipped)."""
    return [os.path.abspath(a[len(OUTPUT_ARG) :]) for a in argv[4:] if a.startswith(OUTPUT_ARG) and a[len(OUTPUT_ARG) :]]
