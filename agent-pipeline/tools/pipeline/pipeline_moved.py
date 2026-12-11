"""The pipeline a driver runs from (its TOOLS dir) must not change under it. At the start of the run a fingerprint (sha256 of each .py file under TOOLS) is taken; before each dispatch the files are compared, and a file gone or changed stops the driver for a relaunch (cli_wave.run_loop). A TOOLS dir outside the project repo (an installed copy) is never watched. `missing_scripts` names the pipeline script of a gate command that is not on disk, so the gate is reported as one that could not start."""

import hashlib
import os
import shlex

MOVED_LINE = "pipeline moved or changed under the running driver: relaunch"  # first BLOCKED line of a driver that found its TOOLS changed
PY_SUFFIX = ".py"  # the files a fingerprint covers
SKIP_DIRS = frozenset({"__pycache__", "tests"})  # bytecode caches and the test folder are not pipeline code: never fingerprinted


def _under(path, root) -> bool:
    """-> True when PATH is ROOT or lies inside it (both made absolute)."""
    root = os.path.abspath(root)
    return os.path.commonpath([os.path.abspath(path), root]) == root


def fingerprint(tools, repo):
    """-> {path relative to TOOLS: sha256 hex} of the .py files under TOOLS; {} when TOOLS does not exist; None when TOOLS is not inside REPO (an installed copy, never watched)."""
    if not _under(tools, repo):
        return None
    out: dict[str, str] = {}
    for dp, dns, fns in os.walk(tools):
        dns[:] = sorted(d for d in dns if d not in SKIP_DIRS)
        for fn in fns:
            if not fn.endswith(PY_SUFFIX):
                continue
            path = os.path.join(dp, fn)
            try:
                with open(path, "rb") as fh:
                    out[os.path.relpath(path, tools)] = hashlib.sha256(fh.read()).hexdigest()
            except OSError:
                continue  # gone between the walk and the read: the compare counts it as gone
    return out


def changed(before, tools, repo) -> list[str]:
    """-> the files of BEFORE (a fingerprint taken at the start) that are gone or changed under TOOLS, sorted; [] when nothing moved or BEFORE is None (not watched)."""
    if before is None:
        return []
    now = fingerprint(tools, repo) or {}
    return sorted(name for name, digest in before.items() if now.get(name) != digest)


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
