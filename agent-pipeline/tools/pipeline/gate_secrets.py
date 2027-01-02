"""Secret scan of the files a task changed: gitleaks on a temp copy of those files (changed vs base, untracked not ignored), so the scan
never walks ignored data. `scan_diff` never raises. Gitleaks missing is a note on stderr and no finding; a failed scan is a finding,
so a broken scanner blocks instead of passing silently. A finding is `file:rule`, never the secret.
A strict scan is for the job of a session of a second provider, which could read a token: it also scans the files of each commit, because a file that a
later commit removes stays in the history of the branch, and a missing gitleaks is a failed scan."""

import json
import os
import shutil
import subprocess
import sys
import tempfile

from .configuration import (
    GITLEAKS_CLEAN_RC,
    GITLEAKS_CONFIG_FILE,
    GITLEAKS_LEAKS_RC,
    GITLEAKS_TOOL,
    SECRET_SCAN_TIMEOUT_S,
)
from .gitx import raw_out, try_run
from .verdicts import BLOCKED, FAIL

REPORT_NAME = "report.json"
SRC_NAME = "src"
COMMIT_FOLDER = "commit-{}"  # the files of one commit in the copy a strict scan reads
FILE_MODES = ("100", "120")  # first digits of the git modes of a file and a link; the rest are submodules


def _note(msg):
    print(f"secret scan: {msg}", file=sys.stderr, flush=True)


def _changed_files(cwd, base):
    """Paths (relative to cwd, the repo root) changed vs base, plus untracked not-ignored files -> sorted list, or None when git fails."""
    names: set[str] = set()
    for args in (("diff", "--name-only", "--diff-filter=d", base), ("ls-files", "--others", "--exclude-standard")):
        r = try_run(cwd, *args)
        if r is None or r.returncode != 0:
            return None
        names.update(n for n in r.stdout.splitlines() if n)
    return sorted(names)


def _copy_files(cwd, names, dest):
    """Copy the regular files of names (not symlinks, not deleted) under dest, keeping their relative paths."""
    for name in names:
        src = os.path.join(cwd, name)
        if os.path.islink(src) or not os.path.isfile(src):
            continue
        target = os.path.join(dest, name)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(src, target)


def _copy_commits(cwd, base, dest) -> None:
    """Write each file as each commit after BASE left it under DEST, one folder per commit. A git that fails raises: the scan fails."""
    changes = ("diff-tree", "-r", "-m", "--root", "--no-commit-id", "--no-renames", "--raw", "--no-abbrev", "--diff-filter=d", "-z")
    for sha in raw_out(cwd, "rev-list", f"{base}..HEAD").decode().split():
        fields = os.fsdecode(raw_out(cwd, *changes, sha)).split("\0")
        top = os.path.join(dest, COMMIT_FOLDER.format(sha))
        for info, name in zip(fields[::2], fields[1::2], strict=False):
            _old, mode, _old_blob, blob, *_ = info.split()
            target = os.path.normpath(os.path.join(top, name))
            if not mode.startswith(FILE_MODES):
                continue
            if not target.startswith(top + os.sep):  # a tree a session made by hand can name `..`
                raise OSError("a commit names a file outside of its tree")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as f:
                f.write(raw_out(cwd, "cat-file", "blob", blob))


def _findings(report, src):
    """gitleaks JSON report -> `file:rule` lines (file relative to the copy root); the secret itself is never read out."""
    with open(report, encoding="utf-8") as f:
        items = json.load(f) or []
    return [f"{os.path.relpath(i.get('File', ''), src)}:{i.get('RuleID', '')}" for i in items]


def _scan(cwd, base, strict):
    names = _changed_files(cwd, base)
    if names is None:
        raise OSError(f"git could not list the files changed vs {base}")
    tmp = tempfile.mkdtemp(prefix="secret-scan-")
    try:
        src = os.path.join(tmp, SRC_NAME)
        os.mkdir(src)
        _copy_files(cwd, names, src)
        if strict:
            _copy_commits(cwd, base, src)
        report = os.path.join(tmp, REPORT_NAME)
        argv = [GITLEAKS_TOOL, "detect", "--no-git", "--source", src, "--redact", "--no-banner", "--report-format", "json", "--report-path", report]
        config = os.path.join(cwd, GITLEAKS_CONFIG_FILE)  # gitleaks looks for it below --source, which is the copy here
        if os.path.isfile(config):
            argv += ["--config", config]
        r = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=SECRET_SCAN_TIMEOUT_S, check=False)
        if r.returncode == GITLEAKS_CLEAN_RC:
            return []
        if r.returncode == GITLEAKS_LEAKS_RC:
            return _findings(report, src)
        return [f"gitleaks exit {r.returncode}: scan failed"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def refusal(findings, notes, strict) -> tuple[str, str] | None:
    """-> the (verdict, note) that ends a task with the lines FINDINGS, or whose scan could not run (NOTES) while it must (STRICT); None when it goes on.
    Without a scan it is BLOCKED: the dev cannot repair the scanner."""
    if findings:
        return FAIL, "\n".join(["secret or path gate: findings in the task diff", *findings])
    if notes and strict:
        return BLOCKED, "\n".join(["secret gate: the work of a session of a second provider must be scanned", *notes])
    return None


def scan_diff(cwd, base, strict=False) -> list[str]:
    """Secret scan of the files changed vs base in the repo cwd -> `file:rule` lines: [] when clean or gitleaks is missing (a note on stderr).
    STRICT: the files of each commit after BASE too, and a missing gitleaks is a `secret scan error:` line.
    The GITLEAKS_CONFIG_FILE of the repo, when it has one, selects the gitleaks rules."""
    if shutil.which(GITLEAKS_TOOL) is None:
        if strict:
            return [f"secret scan error: {GITLEAKS_TOOL} is not installed"]
        _note(f"{GITLEAKS_TOOL} not installed, skipped")
        return []
    try:
        return _scan(cwd, base, strict)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return [f"secret scan error: {type(e).__name__}"]
