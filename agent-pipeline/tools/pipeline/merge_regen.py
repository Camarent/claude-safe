"""Regenerate committed generated files after a wave merge: each `regenerate_after_merge` row runs its command once in the repo, and only the changes under its paths are committed on the stage branch."""

import hashlib
import os
import shlex
import subprocess
from pathlib import PurePosixPath

from . import gitx
from .configuration import BLOCKED, SCRIPT_TIMEOUT_S, regenerate_rows, test_env

REGEN_SUBJECT = "chore(regen): refresh committed generated files after the wave merge"  # the commit subject of a regeneration
REGEN_TAIL_LINES = 20  # output lines a failed regeneration names


def _run_cmd(cmd, repo, env):
    """Run CMD (shlex-split, no shell) in REPO -> the CompletedProcess, or None when CMD does not parse. A timeout raises subprocess.TimeoutExpired."""
    try:
        argv = shlex.split(cmd)
    except ValueError:
        return None
    return subprocess.run(argv, cwd=repo, env=env, capture_output=True, text=True, errors="replace", timeout=SCRIPT_TIMEOUT_S, check=False)


def _digest(repo, file) -> str:
    """-> sha256 of the working-tree content of repo-relative FILE, "" when it is gone (deleted or not a file)."""
    path = os.path.join(repo, file)
    if not os.path.isfile(path):
        return ""
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _status(repo) -> dict[str, str]:
    """-> {repo-relative file: porcelain line + content digest} for every changed or untracked file in REPO (untracked folders listed per file), so a file already dirty that a command rewrites still differs. RuntimeError when git fails."""
    text = gitx.out(repo, "status", "--porcelain", "--untracked-files=all")
    return {line[3:]: f"{line} {_digest(repo, line[3:])}" for line in text.splitlines() if line}


def _under(file, paths) -> bool:
    """True when repo-relative FILE is one of PATHS or lies inside one of them."""
    return any(PurePosixPath(file).is_relative_to(p) for p in paths)


def _leftovers(repo, before, paths) -> list[str]:
    """-> sorted files outside PATHS whose status differs from the BEFORE snapshot (a command wrote or removed them). RuntimeError when git fails."""
    after = _status(repo)
    changed = {f for f in before.keys() | after.keys() if before.get(f) != after.get(f)}
    return sorted(f for f in changed if not _under(f, paths))


def _commit_paths(repo, paths):
    """Stage and commit only PATHS (pathspec) when they differ from HEAD. -> the short sha of the new commit, or None when nothing changed under PATHS."""
    gitx.out(repo, "add", "-A", "--", *paths)
    if gitx.run(repo, "diff", "--cached", "--quiet", "--", *paths).returncode == 0:
        return None
    gitx.out(repo, "commit", "-q", "-m", REGEN_SUBJECT, "--", *paths)
    return gitx.out(repo, "rev-parse", "--short", "HEAD")


def run(a_dir, cfg, repo, lines):
    """Run every regenerate row of CFG in REPO, notes into LINES. -> (BLOCKED, text) when a command fails, does not parse or times out; else None (also when no row is set)."""
    rows = regenerate_rows(cfg)
    env = {**os.environ, **test_env(cfg, a_dir)}
    for row in rows:
        cmd, paths = row["cmd"], row["paths"]
        try:
            before = _status(repo)
        except RuntimeError as e:
            return BLOCKED, f"regenerate `{cmd}`: cannot read the repo status: {e}\n" + "\n".join(lines)
        dirty = sorted(f for f in before if _under(f, paths))
        if dirty:
            return BLOCKED, f"regenerate `{cmd}`: files under {', '.join(paths)} are not clean before the command runs: {', '.join(dirty)}\n" + "\n".join(lines)
        try:
            r = _run_cmd(cmd, repo, env)
        except subprocess.TimeoutExpired:
            return BLOCKED, f"regenerate `{cmd}`: killed after {SCRIPT_TIMEOUT_S:.0f} s\n" + "\n".join(lines)
        except OSError as e:
            return BLOCKED, f"regenerate `{cmd}`: cannot start: {e}\n" + "\n".join(lines)
        if r is None:
            return BLOCKED, f"regenerate `{cmd}`: the command does not parse\n" + "\n".join(lines)
        try:
            leftovers = _leftovers(repo, before, paths)
        except RuntimeError as e:
            return BLOCKED, f"regenerate `{cmd}`: cannot read the repo status: {e}\n" + "\n".join(lines)
        problems = ([f"exit {r.returncode}"] if r.returncode else []) + ([f"changed outside its paths: {', '.join(leftovers)}"] if leftovers else [])
        if problems:
            tail = "\n".join((r.stdout + r.stderr).splitlines()[-REGEN_TAIL_LINES:])
            return BLOCKED, f"regenerate `{cmd}`: {'; '.join(problems)}\n{tail}\n" + "\n".join(lines)
        try:
            sha = _commit_paths(repo, paths)
        except RuntimeError as e:
            return BLOCKED, f"regenerate `{cmd}`: commit failed: {e}\n" + "\n".join(lines)
        lines.append(f"regenerate `{cmd}`: committed {sha}" if sha else f"regenerate `{cmd}`: no change under {', '.join(row['paths'])}")
    return None
