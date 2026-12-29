"""Hub-chain warnings for plan_check: tasks chained by depends only because each one edits the same shared file, or chained although they share no code path at all. A `hub-chain:` warning only (never fails a check)."""

from graphlib import CycleError, TopologicalSorter

from .plan_files import task_paths
from .plan_parallel import codeless_edges
from .shared_lists import is_shared_list

HUB_CHAIN_PREFIX = "hub-chain: "
MIN_CHAIN = 3  # tasks linked in one chain before it is reported


def hub_chain_warnings(d, ents) -> list[str]:
    """-> one `hub-chain:` warning per chain of MIN_CHAIN or more tasks linked by direct depends, where each linked pair shares exactly
    one Predicted path and the same path links the whole chain (the warning names the tasks and that path), then one per chain of
    codeless edges (_codeless_chains). Shared list files (is_shared_list) are no shared path."""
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
    out.extend(
        (
            f"{HUB_CHAIN_PREFIX}{' -> '.join(chain)} are chained by depends but each link shares no code path and names none of "
            "the other's paths: keep an edge only for shared code or a needed result (line deletions in a shared list file are "
            "neither), so the others run in parallel"
        )
        for chain in _codeless_chains(codeless_edges(d, ents))
    )
    return out


def _codeless_chains(edges: list[tuple[str, str]]) -> list[list[str]]:
    """-> the disjoint paths of MIN_CHAIN or more tasks along the (dependency, dependent) EDGES, longest first, each in run order.
    Empty for a depends cycle (cycle_problems reports it). A fan-in of single edges is no chain."""
    before: dict[str, set[str]] = {}
    for dep, dependent in edges:
        before.setdefault(dependent, set()).add(dep)
        before.setdefault(dep, set())
    out: list[list[str]] = []
    while True:
        longest: dict[str, list[str]] = {}
        try:
            for node in TopologicalSorter(before).static_order():
                longest[node] = [*max((longest[p] for p in sorted(before[node])), key=len, default=[]), node]
        except CycleError:
            return out
        chain = max(longest.values(), key=len, default=[])
        if len(chain) < MIN_CHAIN:
            return out
        out.append(chain)
        before = {node: deps - set(chain) for node, deps in before.items() if node not in chain}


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
