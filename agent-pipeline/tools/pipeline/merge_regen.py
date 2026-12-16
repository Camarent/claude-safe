"""Regenerate committed generated files after a wave merge: each `regenerate_after_merge` row runs its command once in the repo, and only the changes under its paths are committed on the stage branch."""

import os
import shlex
import subprocess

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
        cmd = row["cmd"]
        try:
            r = _run_cmd(cmd, repo, env)
        except subprocess.TimeoutExpired:
            return BLOCKED, f"regenerate `{cmd}`: killed after {SCRIPT_TIMEOUT_S:.0f} s\n" + "\n".join(lines)
        except OSError as e:
            return BLOCKED, f"regenerate `{cmd}`: cannot start: {e}\n" + "\n".join(lines)
        if r is None:
            return BLOCKED, f"regenerate `{cmd}`: the command does not parse\n" + "\n".join(lines)
        if r.returncode:
            tail = "\n".join((r.stdout + r.stderr).splitlines()[-REGEN_TAIL_LINES:])
            return BLOCKED, f"regenerate `{cmd}`: exit {r.returncode}\n{tail}\n" + "\n".join(lines)
        try:
            sha = _commit_paths(repo, row["paths"])
        except RuntimeError as e:
            return BLOCKED, f"regenerate `{cmd}`: commit failed: {e}\n" + "\n".join(lines)
        lines.append(f"regenerate `{cmd}`: committed {sha}" if sha else f"regenerate `{cmd}`: no change under {', '.join(row['paths'])}")
    return None
