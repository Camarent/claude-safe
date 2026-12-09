"""Late-wave check for plan_check: a task placed in a later wave than its depends and Predicted-path overlaps need. An error (`late-wave:` never a warning): the planner must move the task to its earliest wave."""

from .plan_files import task_path_modes, wave_conflict

LATE_WAVE_PREFIX = "late-wave: "


def earliest_waves(d, ents) -> dict[str, int]:
    """-> {task id: earliest wave it can take}: 1 + the largest earliest wave among its depends targets and among tasks of an earlier wave whose Predicted paths conflict (plan_files.wave_conflict); 1 when there is none. Computed in wave order, so a chain takes its longest-chain wave. A depends target or a conflict in the same or a later wave is not counted: the depends-order and overlap checks report it."""
    modes = {e["id"]: task_path_modes(d, e["id"]) for e in ents}
    wave_of = {e["id"]: e["wave"] for e in ents}
    done: dict[str, int] = {}
    for e in sorted(ents, key=lambda x: x["wave"]):
        earlier = [x["id"] for x in ents if x["id"] in done and wave_of[x["id"]] < e["wave"]]
        floor = [done[dep] for dep in e["depends"] if dep in earlier]
        floor += [done[x] for x in earlier if wave_conflict(modes[x], modes[e["id"]])]
        done[e["id"]] = 1 + max(floor, default=0)
    return done


def late_wave_problems(d, ents) -> list[str]:
    """-> one `late-wave:` error per task whose wave is later than its earliest wave (earliest_waves), naming that earliest wave."""
    best = earliest_waves(d, ents)
    return [
        f"{LATE_WAVE_PREFIX}{e['id']} is in wave {e['wave']}; its depends and Predicted-path overlaps allow wave {best[e['id']]}"
        for e in ents
        if e["wave"] > best[e["id"]]
    ]
