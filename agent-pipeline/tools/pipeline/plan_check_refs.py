"""plan.py check, per-task part: the anchor refs of one task file. An anchor `path/file.ext:N` must name a file that exists and has at least N lines; a
short path resolves to the one tracked file that ends with it."""

import os
import re
import subprocess
import sys

from . import gitx
from .plan_files import PATH_DIRS, PATH_NAME, paths_in
from .util import read_text

ANCHOR_RE = re.compile(rf"(?<![\w./-])({PATH_DIRS}+{PATH_NAME}\.\w+):(\d+)")


def _suffix_matches(repo, short):
    """-> the tracked files of REPO that end with `/short`; [] when REPO is no git work tree."""
    try:
        r = gitx.run(repo, "ls-files", "-z")
    except (OSError, subprocess.TimeoutExpired):
        return []
    if r.returncode:
        return []
    return [f for f in r.stdout.split("\0") if f.endswith("/" + short)]


def _resolve_short(repo, f, tid, line):
    """-> the repo-relative path for a short anchor path F when exactly one tracked file ends with it (prints a `warn:` naming the full path), else ''."""
    hits = _suffix_matches(repo, f)
    if len(hits) != 1:
        return ""
    print(f"warn: {tid}: anchor {f}:{line} is not repo-relative; use {hits[0]}:{line}", file=sys.stderr)
    return hits[0]


def check_refs(d, tid, repo) -> list[str]:
    """Problems for one task file: an anchor `path/file.ext:N` whose file is missing or shorter than N lines (stale since the plan was written). New
    files in Predicted paths are fine."""
    text = read_text(os.path.join(d, tid + ".md"))
    probs = []
    for f, line in sorted(set(ANCHOR_RE.findall(text))):
        full = os.path.join(repo, f)
        if not os.path.isfile(full):
            if any(f == p.rstrip("/") or f.startswith(p.rstrip("/") + "/") for p in paths_in(text)):
                continue  # the task creates it
            short = _resolve_short(repo, f, tid, line)
            if not short:
                probs.append(f"{tid}: anchor {f}:{line}: file not found in {repo}")
                continue
            full = os.path.join(repo, short)
        try:
            with open(full, encoding="utf-8", errors="replace") as fh:
                n = sum(1 for _ in fh)
        except OSError:
            continue
        if int(line) > n:
            probs.append(f"{tid}: anchor {f}:{line}: file has only {n} lines")
    return probs
