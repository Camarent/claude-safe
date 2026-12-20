"""Same-wave hints for plan_check: a pair of tasks in different waves whose Predicted paths are disjoint, that no depends chain orders, and that the planner could put in one wave (the later task's earliest wave is at most the earlier one's). A `parallel:` warning only (never fails a check)."""

from .configuration import MAX_PARALLEL_TASKS_KEY, PARALLEL_HINT_GAP_DEFAULT, PARALLEL_HINT_GAP_KEY, project
from .plan_files import task_path_modes, wave_conflict
from .plan_late_wave import earliest_waves
from .plan_rules_gates import transitive_deps
from .stagedir import workspace_of

PARALLEL_WARN_PREFIX = "parallel: "  # a warning line: never fails a check (errors_of)


def _actionable_pairs(d, ents) -> list[tuple[dict, dict]]:
    """-> (early, late) pairs in different waves with disjoint Predicted paths, no depends chain between them, and a late task whose earliest wave (plan_late_wave.earliest_waves) is at most the early task's wave: the planner can move it into that wave."""
    modes = {e["id"]: task_path_modes(d, e["id"]) for e in ents}
    held = {e["id"]: transitive_deps(ents, e["id"]) for e in ents}
    best = earliest_waves(d, ents)
    out = []
    for i, a in enumerate(ents):
        for b in ents[i + 1 :]:
            if a["wave"] == b["wave"]:
                continue
            early, late = (a, b) if a["wave"] < b["wave"] else (b, a)
            if not modes[early["id"]] or not modes[late["id"]]:
                continue
            if early["id"] in held[late["id"]] or late["id"] in held[early["id"]]:
                continue
            if wave_conflict(modes[early["id"]], modes[late["id"]]):
                continue
            if best[late["id"]] > early["wave"]:
                continue
            out.append((early, late))
    return out


def parallel_candidates(d, ents) -> list[str]:
    """-> one `parallel:` summary warning when the actionable pairs (_actionable_pairs) outnumber the project setting parallel_hint_gap (default PARALLEL_HINT_GAP_DEFAULT): their count, the narrowest wave among them, and a note that the runtime width is capped by max_parallel_tasks, so the planner moves the later task into the earlier wave. Empty otherwise."""
    pairs = _actionable_pairs(d, ents)
    gap = int(project(workspace_of(d)).get(PARALLEL_HINT_GAP_KEY) or PARALLEL_HINT_GAP_DEFAULT)
    if len(pairs) <= gap:
        return []
    width = {e["wave"]: sum(1 for x in ents if x["wave"] == e["wave"]) for e in ents}
    narrow = min(width[early["wave"]] for early, _ in pairs)
    return [
        (
            f"{PARALLEL_WARN_PREFIX}{len(pairs)} task pair(s) in different waves touch disjoint paths and no depends chain orders them; the narrowest such wave holds {narrow} task(s). "
            f"The runtime width is capped by {MAX_PARALLEL_TASKS_KEY}, not by the wave plan: move the later task of each pair into the earlier wave ({PARALLEL_HINT_GAP_KEY} allows {gap})."
        )
    ]
