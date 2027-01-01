"""Hub-chain warnings for plan_check: tasks chained by depends only because each one edits the same shared file. A `hub-chain:` warning only (never fails a check)."""

from .plan_files import task_paths
from .shared_lists import is_shared_list

HUB_CHAIN_PREFIX = "hub-chain: "
MIN_CHAIN = 3  # tasks linked in one chain before it is reported


def hub_chain_warnings(d, ents) -> list[str]:
    """-> one `hub-chain:` warning per chain of MIN_CHAIN or more tasks linked by direct depends, where each linked pair shares exactly
    one Predicted path and the same path links the whole chain (the warning names the tasks and that path).
    Shared list files (is_shared_list) are no shared path."""
    paths = {e["id"]: {p for p in task_paths(d, e["id"]) if not is_shared_list(p)} for e in ents}
    by_hub: dict[str, dict[str, set[str]]] = {}
    for e in ents:
        for dep in e["depends"]:
            if dep not in paths:
                continue
            shared = paths[dep] & paths[e["id"]]
            if len(shared) != 1:
                continue
            (hub,) = shared
            adj = by_hub.setdefault(hub, {})
            adj.setdefault(dep, set()).add(e["id"])
            adj.setdefault(e["id"], set()).add(dep)
    out: list[str] = []
    for hub in sorted(by_hub):
        out.extend(
            f"{HUB_CHAIN_PREFIX}{', '.join(chain)} are chained by depends only through {hub}: move that one edit into a final task so the others run in parallel"
            for chain in _components(by_hub[hub])
            if len(chain) >= MIN_CHAIN
        )
    return out


def _components(adj: dict[str, set[str]]) -> list[list[str]]:
    """-> the connected groups of task ids in ADJ, each sorted, in sorted order."""
    seen: set[str] = set()
    out = []
    for start in sorted(adj):
        if start in seen:
            continue
        group, todo = [], [start]
        seen.add(start)
        while todo:
            node = todo.pop()
            group.append(node)
            for nxt in adj[node]:
                if nxt not in seen:
                    seen.add(nxt)
                    todo.append(nxt)
        out.append(sorted(group))
    return out
