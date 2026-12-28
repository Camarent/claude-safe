"""Chain advice for plan_check: depends links that need not be chain links. Warnings only (never fail a check).

`chain-merge:` (C1): a straight depends chain (each link: one dependency, one dependent) of small tasks
(at most CHAIN_SMALL_FILES Predicted paths each) where each link shares a code file. Named as one mergeable
task, only when the merged Predicted file count stays within TASK_FILES_FAIL.
`chain-docs:` (C2): a depends link whose two tasks share only docs or test files. Named with those files.
C3: a link that shares a code file, or whose dependent task file names a Predicted code path of the
dependency, is not named.
"""

import os

from .configuration import CHAIN_SMALL_FILES, TASK_FILES_FAIL
from .plan_files import TASK_FIELDS, task_paths
from .plan_pins import is_test_path
from .plan_rules_gates import is_docs_path
from .util import read_text

MERGE_PREFIX = "chain-merge: "
DOCS_PREFIX = "chain-docs: "


def _docs_or_test(path) -> bool:
    return is_docs_path(path) or is_test_path(path)


def _links(ents) -> list[tuple[str, str]]:
    """-> (dep, dependent) for each depends entry of ENTS whose dependency is also in ENTS."""
    ids = {e["id"] for e in ents}
    return [(dep, e["id"]) for e in ents for dep in e["depends"] if dep in ids]


def _scan(d, ents):
    """-> (Predicted paths per id, task file text without its Predicted paths line per id, depends links) of ENTS in stage folder D."""
    paths = {e["id"]: set(task_paths(d, e["id"])) for e in ents}
    prefix = TASK_FIELDS["paths"] or ""  # None only for "title"
    texts = {e["id"]: "\n".join(x for x in read_text(os.path.join(d, f"{e['id']}.md")).splitlines() if not x.startswith(prefix)) for e in ents}
    return paths, texts, _links(ents)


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


def _docs_links(paths, texts, links) -> list[tuple[str, str, list[str]]]:
    """-> (dep, dependent, shared files) per link sharing only docs or test files, unless the dependent names a code path of the dep (C3)."""
    out = []
    for dep, t in links:
        shared = paths[dep] & paths[t]
        if not shared or not all(_docs_or_test(p) for p in shared):
            continue
        if any(not _docs_or_test(p) and p in texts[t] for p in paths[dep]):
            continue
        out.append((dep, t, sorted(shared)))
    return out


def advice_parts(d, ents) -> tuple[list[tuple[list[str], int]], list[tuple[str, str, list[str]]]]:
    """-> (mergeable chains as (ids, merged file count), droppable depends links as (dep, dependent, shared files)) of ENTS in stage folder D."""
    paths, texts, links = _scan(d, ents)
    return _merge_chains(paths, links), _docs_links(paths, texts, links)


def chain_advice(d, ents) -> list[str]:
    """-> one `chain-merge:` line per mergeable chain, one `chain-docs:` line per droppable depends link of ENTS in folder D."""
    merges, drops = advice_parts(d, ents)
    why = "are a straight depends chain of small tasks sharing code files: merge them into one task"
    out = [f"{MERGE_PREFIX}{', '.join(ids)} {why} ({n} predicted files, within {TASK_FILES_FAIL})" for ids, n in merges]
    why = "share only docs or test files"
    out += [f"{DOCS_PREFIX}{dep} -> {t} {why} ({', '.join(shared)}): drop that depends link" for dep, t, shared in drops]
    return out


def longest_chain(ents, merges=(), dropped=()) -> int:
    """-> most tasks on one depends path of ENTS, each chain in MERGES (lists of ids) counted once, and the (dep, dependent) links in DROPPED removed."""
    rep = {x: chain[0] for chain in merges for x in chain}
    grp = {e["id"]: rep.get(e["id"], e["id"]) for e in ents}
    succ: dict[str, set[str]] = {g: set() for g in grp.values()}
    gone = set(dropped)
    for dep, t in _links(ents):
        if (dep, t) not in gone and grp[dep] != grp[t]:
            succ[grp[dep]].add(grp[t])
    memo: dict[str, int] = {}

    def depth(node: str) -> int:
        if node not in memo:
            memo[node] = 1 + max((depth(nxt) for nxt in succ[node]), default=0)
        return memo[node]

    return max((depth(g) for g in succ), default=0)
