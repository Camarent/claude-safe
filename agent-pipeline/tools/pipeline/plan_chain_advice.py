"""Chain advice for plan_check, a warning only (never fails a check).

`chain-merge:`: a straight depends chain (each link: one dependency, one dependent) of small tasks
(at most CHAIN_SMALL_FILES Predicted paths each) where each link shares a code file. Named as one mergeable
task, only when the merged Predicted file count stays within TASK_FILES_FAIL.
"""

from .configuration import CHAIN_SMALL_FILES, TASK_FILES_FAIL
from .plan_files import task_paths
from .plan_pins import is_test_path
from .plan_rules_gates import is_docs_path

MERGE_PREFIX = "chain-merge: "


def _docs_or_test(path) -> bool:
    return is_docs_path(path) or is_test_path(path)


def _links(ents) -> list[tuple[str, str]]:
    """-> (dep, dependent) for each depends entry of ENTS whose dependency is also in ENTS."""
    ids = {e["id"] for e in ents}
    return [(dep, e["id"]) for e in ents for dep in e["depends"] if dep in ids]


def _mergeable_links(paths, links) -> dict[str, set[str]]:
    """-> neighbours per task id, over the straight-chain links between two small tasks that share a code file."""
    deps_of: dict[str, list[str]] = {}
    dependents_of: dict[str, list[str]] = {}
    for dep, t in links:
        deps_of.setdefault(t, []).append(dep)
        dependents_of.setdefault(dep, []).append(t)
    adj: dict[str, set[str]] = {}
    for dep, t in links:
        if len(deps_of[t]) != 1 or len(dependents_of[dep]) != 1:
            continue
        if len(paths[dep]) > CHAIN_SMALL_FILES or len(paths[t]) > CHAIN_SMALL_FILES:
            continue
        if not any(not _docs_or_test(p) for p in paths[dep] & paths[t]):
            continue
        adj.setdefault(dep, set()).add(t)
        adj.setdefault(t, set()).add(dep)
    return adj


def _merge_chains(paths, links) -> list[tuple[list[str], int]]:
    """-> (sorted ids, merged file count) per chain of _mergeable_links whose merged count fits TASK_FILES_FAIL."""
    adj = _mergeable_links(paths, links)
    out = []
    seen: set[str] = set()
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
        merged = set().union(*(paths[x] for x in group))
        if len(merged) <= TASK_FILES_FAIL:  # a group comes from a link, so it has two tasks or more
            out.append((sorted(group), len(merged)))
    return out


def chain_advice(d, ents) -> list[str]:
    """-> one `chain-merge:` line per mergeable chain of ENTS in folder D."""
    paths = {e["id"]: set(task_paths(d, e["id"])) for e in ents}
    why = "are a straight depends chain of small tasks sharing code files: merge them into one task"
    return [f"{MERGE_PREFIX}{', '.join(ids)} {why} ({n} predicted files, within {TASK_FILES_FAIL})" for ids, n in _merge_chains(paths, _links(ents))]
