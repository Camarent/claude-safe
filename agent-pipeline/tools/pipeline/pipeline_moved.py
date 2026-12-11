"""The pipeline a driver runs from (its TOOLS dir) must not change under it. At the start of the run a fingerprint (sha256 of each .py file under TOOLS) is taken; before each dispatch the files are compared, and a file gone or changed stops the driver for a relaunch (cli_wave.run_loop). A TOOLS dir outside the project repo (an installed copy) is never watched. `missing_scripts` names the pipeline script of a gate command that is not on disk, so the gate is reported as one that could not start."""

import hashlib
import os
import shlex
import sys

MOVED_LINE = "pipeline moved or changed under the running driver: relaunch"  # first BLOCKED line of a driver that found its TOOLS changed
PY_SUFFIX = ".py"  # the files a fingerprint covers
SKIP_DIRS = frozenset({"__pycache__", "tests"})  # bytecode caches and the test folder are not pipeline code: never fingerprinted
_START: dict = {}  # (TOOLS, repo) -> the fingerprint taken at the first call of this process (start_fingerprint)


class Moved(Exception):
    """Raised by cli_wave.run_loop when the pipeline moved: NAMES are the changed files; STOP writes the BLOCKED copy and -> the exit code."""

    def __init__(self, names, stop):
        super().__init__(f"{MOVED_LINE}: {', '.join(names)}")
        self.names = names
        self.stop = stop


def run_guarded(run, restart):
    """-> the exit code of RUN(). When it raises Moved (its locks are released by then), the driver restarts through RESTART (the composition root's restarter; None = no restart); an OSError from the restart, or no restart, stops it BLOCKED."""
    try:
        return run()
    except Moved as moved:
        if restart is not None:
            try:
                return restart()
            except OSError:
                pass
        return moved.stop()


def restarter(interpreter, orig_argv, script, execv=os.execv, exists=os.path.isfile):
    """-> the restart function of the composition root: it flushes the output and execs INTERPRETER with ORIG_ARGV without its first entry, so the driver runs again from the moved pipeline. It raises OSError first when SCRIPT (the file the process was started with) is gone. EXECV and EXISTS are injected: a test never execs."""

    def restart():
        if not exists(script):
            raise OSError(f"{script} is gone: nothing to restart")
        sys.stdout.flush()
        sys.stderr.flush()
        execv(interpreter, [interpreter, *orig_argv[1:]])
        return 0  # execv does not return; an injected execv in a test does

    return restart


def start_fingerprint(tools, repo):
    """-> the fingerprint of TOOLS taken at the first call in this process (fingerprint), so a change between two phase runs of one feature is still seen."""
    key = (os.path.abspath(tools), os.path.abspath(repo))
    if key not in _START:
        _START[key] = fingerprint(tools, repo)
    return _START[key]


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
