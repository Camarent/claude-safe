"""Security-audit trigger: decides from the base..work diff whether the Opus sec audit runs (path globs and risky diff lines)."""

import fnmatch
import re
import subprocess

from . import gitx
from .audit_format import audit_base, stage_work_branch
from .configuration import SEC_AUDIT_CONTENT, SEC_AUDIT_PATHS, SEC_AUDIT_WORDS, SEC_CODE_EXTS


def _is_test_path(f):
    parts = f.split("/")
    base = parts[-1]
    return any(x in ("test", "tests", "__tests__", "spec") for x in parts[:-1]) or bool(re.match(r"(test_|.*_test\.|.*\.test\.|.*\.spec\.|conftest)", base))


def _is_code_path(f):
    return f.endswith(SEC_CODE_EXTS) and not _is_test_path(f)


def sec_path_hit(path, pats) -> bool:
    """True when PATH (case-insensitive) matches a glob of PATS; with the default list also when a word of SEC_AUDIT_WORDS is a word of the basename."""
    low = path.lower()
    if any(fnmatch.fnmatch(low, str(p).lower()) for p in pats):
        return True
    if list(pats) == SEC_AUDIT_PATHS:
        return bool(set(re.split(r"[^a-z0-9]+", low.rsplit("/", 1)[-1])) & set(SEC_AUDIT_WORDS))
    return False


def _risky_hunk_line(ln) -> bool:
    """True for a removed line, or an added line matching SEC_AUDIT_CONTENT."""
    return ln.startswith("-") or (ln.startswith("+") and bool(re.search(SEC_AUDIT_CONTENT, ln[1:], re.I)))


def sec_diff_hit(diff) -> bool:
    """True when a unified -U0 DIFF (with -M) adds a line matching SEC_AUDIT_CONTENT in a code file, or deletes any line of a non-test code file (a removed check or guard). Pure renames have no hunks."""
    cur, in_hunk = "", False
    for ln in diff.splitlines():
        if ln.startswith("diff --git "):
            in_hunk = False
            cur = ln.rsplit(" b/", 1)[-1].strip('"')
        elif in_hunk:
            if _is_code_path(cur.lower()) and _risky_hunk_line(ln):
                return True
        elif ln.startswith("@@"):
            in_hunk = True
        elif ln.startswith("+++ ") and ln[4:] != "/dev/null":
            cur = ln[4:].removeprefix("b/").strip('"')
    return False


def sec_audit_needed(a, cfg, audit_dir) -> bool:
    """The Opus sec audit runs only when the diff base..work branch touches a security path (`sec_audit_paths`, fnmatch, case-insensitive; default configuration.SEC_AUDIT_PATHS)
    or sec_diff_hit (a risky added line, or any deleted line, in a code file). `["*"]` always runs. An unreadable or empty diff keeps the audit."""
    return sec_needed_in(cfg, audit_dir, f"{audit_base(a, cfg)}...{stage_work_branch(a, cfg)}", empty=True)


def sec_needed_in(cfg, repo: str, rng: str, empty: bool = False, unread: bool = True) -> bool:
    """-> sec_audit_needed for the range RNG of REPO. EMPTY is the answer for a range without a changed file, UNREAD the one for
    a range git cannot read; one with an open end is such a range: git would take HEAD for it."""
    pats = cfg.get("sec_audit_paths")
    if not isinstance(pats, list) or not pats:
        pats = SEC_AUDIT_PATHS
    if "*" in pats:
        return True
    if not all(rng.split("...")):
        return unread
    try:
        r = gitx.run(repo, "-c", "core.quotepath=off", "diff", "-M", "--name-only", rng)
        files = r.stdout.splitlines()
        if r.returncode or not files:
            return unread if r.returncode else empty
        if any(sec_path_hit(f, pats) for f in files):
            return True
        diff = gitx.run(repo, "-c", "core.quotepath=off", "diff", "-M", "-U0", rng).stdout
    except subprocess.TimeoutExpired:
        return unread
    return sec_diff_hit(diff)
