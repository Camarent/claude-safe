"""The stop for a script step that repeats: it ran again and again with no new agent report, so its result is not being read."""

from .configuration import EV_DISPATCH, EV_REPORT, EV_RETRY, MANUAL_RETRY_KEY, SCRIPT_REPEAT_MAX, tool_cmd
from .entry import name_of_stage


def repeating(evs, d, why_from) -> bool:
    """True when the script step `d` already ran SCRIPT_REPEAT_MAX times with the same `why` since the task's last agent report
    or manual `retry`:
    its result is not being read, and running it again would loop."""
    if d["agent"] != "script":
        return False
    why, runs = d.get("why") or why_from(evs, d), 0
    for e in reversed(evs):
        if e.get("task") != d["task"]:
            continue
        if (e["ev"] == EV_REPORT and e.get("role") != "script") or (e["ev"] == EV_RETRY and e.get(MANUAL_RETRY_KEY)):
            break
        runs += e["ev"] == EV_DISPATCH and e.get("role") == "script" and e.get("why") == why
    return runs >= SCRIPT_REPEAT_MAX


def problem(stage, evs, dispatches, why_from) -> str | None:
    """-> the ask message when one of DISPATCHES is a script step that repeats, else None."""
    stuck = next((d for d in dispatches if repeating(evs, d, why_from)), None)
    if stuck is None:
        return None
    orch, name, step_id = tool_cmd("orch.py"), name_of_stage(stage), stuck["task"]
    return (
        f"{step_id}: the same script step ran {SCRIPT_REPEAT_MAX} times with no new agent report; see orch.jsonl. "
        f"Fix the cause, then `{orch} retry {name} --step {step_id}`, or drop the step with `{orch} skip {name} --step {step_id}`."
    )
