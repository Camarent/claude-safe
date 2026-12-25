"""Late-wave check for plan_check: a task placed in a later wave than its depends and Predicted-path overlaps need. An error (`late-wave:` never a warning): the planner must move the task to its earliest wave."""

from .plan_files import started_tasks, task_path_modes, wave_conflict

LATE_WAVE_PREFIX = "late-wave: "


def _floor_wave(e, ents, wave_of, done, modes) -> int:
    """1 + the largest earliest wave among E's depends targets and earlier-wave tasks whose Predicted paths conflict with E's; 1 when there is none."""
    earlier = [x["id"] for x in ents if x["id"] in done and wave_of[x["id"]] < e["wave"]]
    floor = [done[dep] for dep in e["depends"] if dep in earlier]
    floor += [done[x] for x in earlier if wave_conflict(modes[x], modes[e["id"]])]
    return 1 + max(floor, default=0)


def _skip_started_waves(best, started_waves) -> int:
    """The first wave >= BEST in which no task has started."""
    while best in started_waves:
        best += 1
    return best


def earliest_waves(d, ents) -> dict[str, int]:
    """-> {task id: earliest wave it can take}: the floor wave (_floor_wave), computed in wave order so a chain takes its longest-chain wave; a depends target or a conflict in the same or a later wave is not counted: the depends-order and overlap checks report it. A task that has not started (plan_files.started_tasks) and does not itself sit in a started wave cannot take a started wave either: its earliest wave skips the waves in which a task has started (_skip_started_waves)."""
    started = started_tasks(d)
    started_waves = {e["wave"] for e in ents if e["id"] in started}
    modes = {e["id"]: task_path_modes(d, e["id"]) for e in ents}
    wave_of = {e["id"]: e["wave"] for e in ents}
    done: dict[str, int] = {}
    for e in sorted(ents, key=lambda x: x["wave"]):
        best = _floor_wave(e, ents, wave_of, done, modes)
        if e["id"] not in started and e["wave"] not in started_waves:
            best = _skip_started_waves(best, started_waves)
        done[e["id"]] = best
    return done


def late_wave_problems(d, ents) -> list[str]:
    """-> one `late-wave:` error per task whose wave is later than its earliest wave (earliest_waves), naming that earliest wave."""
    best = earliest_waves(d, ents)
    return [
        f"{LATE_WAVE_PREFIX}{e['id']} is in wave {e['wave']}; its depends and Predicted-path overlaps allow wave {best[e['id']]}"
        for e in ents
        if e["wave"] > best[e["id"]]
    ]
