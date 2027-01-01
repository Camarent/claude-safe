"""ctx_config: the code search tuning, the index refresh and the repo roots a request touches. No model; pipeline and audit import this, not plan_context."""

import os
import re
import sys
import time
from typing import Any

from pipeline import worktree_base

from search.lpcall import lp

CTX_DEFAULTS: dict[str, Any] = {
    "ignore": [".cache/*", ".work*", "*.mp3", "content/*", "node_modules/*", "target/*", "dist/*", "cargo-target/*", ".gitignore", "*/.gitignore"],
    "per_section": 25,
    "model": True,
    "mode": "explore",  # "explore": local model explores throwaway checkouts; "batch": batch naming
}


def ctx_config(workspace):
    """-> CTX_DEFAULTS with the folder WORKSPACE, whose repos the lookups cover (indexed_repos)."""
    return {**CTX_DEFAULTS, "workspace": os.path.abspath(workspace)}


def ensure_index(workspace):
    """Refresh the code index of every repo of WORKSPACE (indexed_repos), one after another. -> [(repo, seconds)]; a failing `lp index` only costs its time."""
    done = []
    for r in indexed_repos(workspace):
        if not os.path.isdir(os.path.join(r, ".code-index")):
            print(f"indexing {r}: first build, can take minutes", file=sys.stderr, flush=True)
        t = time.time()
        lp(r, "index", t=1800)
        done.append((r, round(time.time() - t)))
    return done


def indexed_repos(workspace) -> list[str]:
    """-> WORKSPACE when it is a git repo, then each repo nested in it (worktree_base.nested_repos): the repos `ensure_index` refreshes."""
    own = [workspace] if os.path.exists(os.path.join(workspace, ".git")) else []
    return own + [os.path.join(workspace, rel) for rel in sorted(worktree_base.nested_repos(workspace))]


def pick_roots(repo, text, cfg=None):
    """[REPO, then every nested git repo a path in TEXT points into, then every other indexed repo]. Any course may hold the code a request touches, so each indexed repo gets a pack."""
    workspace = (cfg or {}).get("workspace")
    named = [pick_root(repo, tok) for tok in re.findall(r"[\w.-]+(?:/[\w.-]+)+", text)]
    roots: dict[str, str] = {}  # real path -> the root as given: `.` and its absolute path are one repo
    for d in (repo, *(indexed_repos(workspace) if workspace else ()), *named):
        roots.setdefault(os.path.realpath(d), d)
    return list(roots.values())


def pick_root(repo, text):
    """The nested git repo under REPO that a path in TEXT points into (private courses are their own repo), else REPO."""
    best = repo
    for tok in re.findall(r"[\w.-]+(?:/[\w.-]+)+", text):
        for base in (repo, os.path.dirname(os.path.abspath(repo))):
            d = os.path.abspath(os.path.join(base, tok))
            while d != base and not os.path.isdir(d):
                d = os.path.dirname(d)
            while d.startswith(os.path.abspath(repo) + os.sep):
                if os.path.exists(os.path.join(d, ".git")):
                    if len(d) > len(best):
                        best = d
                    break
                d = os.path.dirname(d)
    return best
