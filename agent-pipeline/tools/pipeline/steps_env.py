"""Environment repair: a red test run or red task gates that name a missing environment piece (module, config, command) get the job worktree's `worktree_setup` rerun once, then the red step runs again. An environment red is no dev try; a second one goes to the lead."""

from .configuration import (
    CAUSE_ENV_REPAIR_GATES,
    CAUSE_ENV_REPAIR_TEST,
    ENV_REPAIR_MAX,
    ENV_REPAIR_WHY,
    EV_DISPATCH,
    TASK_GATES_WHY,
    TEST_RUN_WHY,
    tool_cmd,
)
from .event_cause import cause

TEST_KIND, GATES_KIND = TEST_RUN_WHY, TASK_GATES_WHY  # the red step that runs again after the repair


def _repair_events(events, tid):
    return [e for e in events if e.get("task") == tid and e["ev"] == EV_DISPATCH and cause(e) in (CAUSE_ENV_REPAIR_TEST, CAUSE_ENV_REPAIR_GATES)]


def env_repair(a, tid: str, rid: str, kind: str, events: list[dict]) -> dict | None:
    """-> the repair dispatch (a script step) while the task has repairs left, else None. EVENTS: the whole orch log, so the count survives a replay."""
    if len(_repair_events(events, tid)) >= ENV_REPAIR_MAX:
        return None
    return {
        "action": "dispatch",
        "id": rid,
        "agent": "script",
        "model": None,
        "task": tid,
        "role": "script",
        "why": f"{ENV_REPAIR_WHY}: {kind}",
        "prompt": f"{tool_cmd('testrun.py')} --stage {a.stage} --task {tid} --dir {getattr(a, 'dir', '.')} --repair-env",
    }


def env_repair_kind(mine: list[dict], rid: str) -> str:
    """The red step (TEST_KIND or GATES_KIND) that the repair dispatch `rid` was made for."""
    rep = next((e for e in mine if e["ev"] == EV_DISPATCH and e.get("id") == rid), None)
    return TEST_KIND if rep is not None and cause(rep) == CAUSE_ENV_REPAIR_TEST else GATES_KIND
