"""The shape of a plan: what a script advises before the planner starts (one stage or phases, from a rough size estimate), and the record of a finished plan
that is over a shape limit. Both only tell: a finished plan is kept."""

from . import metrics
from .configuration.plan_tool import PLAN_OVER_EVENT, SHAPE_KINDS, SIZE_MIN_ENTRIES, TASKS_PER_ENTRY, TASKS_PER_NAMED_FILE
from .plan_problem import Problem


def estimate(entries: int, files: int) -> tuple[int, str]:
    """-> (the planned tasks a request with ENTRIES backlog entries that names FILES files tends to get, what the number comes from);
    (0, "") with nothing to go by."""
    if entries >= SIZE_MIN_ENTRIES:
        return round(entries * TASKS_PER_ENTRY), f"{entries} backlog entries, {TASKS_PER_ENTRY} tasks each in stored plans"
    if files:
        return max(1, round(files * TASKS_PER_NAMED_FILE)), f"{files} files the request names, {TASKS_PER_NAMED_FILE} tasks each in stored plans"
    return 0, ""


def advice(cfg, entries: int, files: int) -> str:
    """-> the size and shape advice for a request: the estimate, the shape it speaks for, the limits of a project with the settings CFG and what counts."""
    size, source = estimate(entries, files)
    flat, phase = int(cfg.get("phase_size") or 0), int(cfg.get("max_tasks") or 0)
    if not size:
        told = "No size estimate: the request names no files and lists no entries. Count the files of each task before you choose the shape."
    elif flat and size > flat:
        told = f"Estimate: about {size} tasks ({source}; rough, half to double). That speaks for phases."
    else:
        told = f"Estimate: about {size} tasks ({source}; rough, half to double). That speaks for one stage."
    return (
        f"{told}\nOne stage is meant for at most {flat or 'any number of'} tasks (phase_size), a phase for at most {phase or 'any number of'} (max_tasks). "
        "Tasks not yet started count; a manual step (`ops-N`) does not. This is advice: choose by the work. A finished plan that is over a limit is kept: "
        "the check says so as an `[advisory]`. Do not merge, cut or write it again for the number alone.\n"
    )


def record_over(c, probs) -> list[str]:
    """Record in metrics.jsonl the findings of PROBS that say the plan is over a shape limit (SHAPE_KINDS). -> those findings."""
    over = [p for p in probs if Problem.parse(p).kind in SHAPE_KINDS]
    if over:
        metrics.event(c, PLAN_OVER_EVENT, findings=over)
    return over
