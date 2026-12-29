"""Same-wave hints for plan_check: a depends edge between two tasks whose Predicted paths are disjoint, where the dependent task file names no Predicted path of the dependency: the edge may be one no code needs. A `parallel:` warning only (never fails a check)."""

import os
import re

from .configuration import PARALLEL_HINT_GAP_DEFAULT, PARALLEL_HINT_GAP_KEY, QRUN_PATTERN, project
from .plan_files import task_path_modes, wave_conflict
from .shared_lists import is_shared_list
from .stagedir import workspace_of
from .util import read_text

PARALLEL_WARN_PREFIX = "parallel: "  # a warning line: never fails a check (errors_of)


def _names(text, path) -> bool:
    """True when TEXT names the repo-relative PATH, bare, as `./PATH` or under an absolute folder (a worktree). The tail of another relative path
    is not a name, nor is the test wrapper a command runs through (QRUN_PATTERN)."""
    text = re.sub(rf"{QRUN_PATTERN}\s+--(?=\s)", "", text)
    return re.search(rf"(?<![\w./-])(?:\./|/(?:[\w.-]+/)*)?{re.escape(path)}(?![\w-])", text) is not None


def codeless_edges(d, ents) -> list[tuple[str, str]]:
    """-> (dependency, dependent) direct depends edges whose two tasks list Predicted paths that do not conflict, and whose
    dependent task file names none of the dependency's Predicted paths. Shared list files (is_shared_list) are no code: they
    neither conflict nor count as named."""
    modes = {e["id"]: task_path_modes(d, e["id"]) for e in ents}
    out = []
    for e in ents:
        if not modes[e["id"]]:
            continue
        text = read_text(os.path.join(d, f"{e['id']}.md"))
        for dep in e["depends"]:
            if not modes.get(dep) or wave_conflict(modes[dep], modes[e["id"]]):
                continue
            if any(_names(text, path) for path, _ in modes[dep] if not is_shared_list(path)):
                continue
            out.append((dep, e["id"]))
    return out


def parallel_candidates(d, ents) -> list[str]:
    """-> one `parallel:` summary warning when the droppable edges (codeless_edges) outnumber the project setting parallel_hint_gap (default PARALLEL_HINT_GAP_DEFAULT): their count, the edges, and a note to drop an edge that no code needs. Empty otherwise."""
    edges = codeless_edges(d, ents)
    gap = int(project(workspace_of(d)).get(PARALLEL_HINT_GAP_KEY) or PARALLEL_HINT_GAP_DEFAULT)
    if len(edges) <= gap:
        return []
    listed = ", ".join(f"{dep} -> {dependent}" for dep, dependent in edges)
    return [
        (
            f"{PARALLEL_WARN_PREFIX}{len(edges)} depends edge(s) join tasks with disjoint Predicted paths whose task file never names the other's paths ({listed}); "
            f"drop an edge that no code needs ({PARALLEL_HINT_GAP_KEY} allows {gap})."
        )
    ]
