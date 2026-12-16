"""plan.py check: two tasks of one wave where one lists a tracked file in Predicted paths and the other names that file in its Goal or Done line without listing it: `wave-share:` errors. Not mounted yet (task 18 mounts it in check_stage and check_feature)."""

import os
import re
import subprocess

from . import gitx, task_text
from .plan_files import PATH_FILE, path_modes, paths_in, wave_conflict
from .plan_finding_fmt import wave_share_msg
from .util import read_text


def _tracked(d) -> set[str]:
    """Repo-relative paths of the tracked files of the repo holding D; empty when D is no git work tree."""
    try:
        out = gitx.try_out(d, "ls-files", "--full-name", "-z", "--", ":/")
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return set(out.split("\0")) if out else set()


def _named(text) -> set[str]:
    """Path-like words of the Goal: and Done: lines of a task file's text."""
    names: set[str] = set()
    for _, value in task_text.lines(text, "Goal", "Done"):
        names.update(m.group(0) for m in re.finditer(PATH_FILE, value))
    return names


def wave_share_problems(d, ents) -> list[str]:
    """`wave-share:` errors for stage dir D and its TASKS.md entries ENTS: task A lists tracked file F in Predicted paths, task B of the same wave names F without listing it, and A and F conflict under wave_conflict. One error per (A, B) pair, naming the first such F."""
    tracked = _tracked(d)
    if not tracked:
        return []
    texts = {e["id"]: read_text(os.path.join(d, e["id"] + ".md")) for e in ents}
    probs: list[str] = []
    for a in ents:
        for b in ents:
            if a["id"] == b["id"] or a["wave"] != b["wave"]:
                continue
            outside = sorted((_named(texts[b["id"]]) & tracked) - set(paths_in(texts[b["id"]])))
            for f in outside:
                if wave_conflict(path_modes(texts[a["id"]]), [(f, "")]) is not None:
                    probs.append(wave_share_msg(a["id"], b["id"], f))
                    break
    return probs
