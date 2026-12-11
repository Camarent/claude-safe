"""`missing_scripts` names the pipeline script of a gate command that is not on disk, so the gate is reported as one that could not start (final_check)."""

import os
import shlex

PY_SUFFIX = ".py"  # the words of a gate command that name a pipeline script


def _under(path, root) -> bool:
    """-> True when PATH is ROOT or lies inside it (both made absolute)."""
    root = os.path.abspath(root)
    return os.path.commonpath([os.path.abspath(path), root]) == root


def missing_scripts(cmd, repo, tools) -> list[str]:
    """-> the .py words of the shell command CMD that name a file under TOOLS which is not on disk, relative to TOOLS, in command order; [] when none or CMD does not split. Relative words are read against REPO."""
    try:
        words = shlex.split(cmd)
    except ValueError:
        return []
    missing = []
    for word in words:
        if not word.endswith(PY_SUFFIX):
            continue
        path = os.path.normpath(os.path.join(repo, word))
        if _under(path, tools) and not os.path.isfile(path):
            missing.append(os.path.relpath(path, tools))
    return missing
