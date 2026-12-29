"""Seed a fresh job worktree: index, build outputs, mtimes, requirements and the setup commands (moved out of worktree)."""

import glob
import os
import pathlib
import shutil
import subprocess
import time

from . import util, worktree_base, worktree_merge
from .configuration import EV_SETUP, METRICS_LOG, PROJECT_DEFAULTS, WORK_DIR


def seed_index(src, dst) -> None:
    """Copy the main checkout's code index (index.db, ctx-cache.json) into a new worktree: the refresh is by content hash, so only edited files are re-parsed and re-embedded."""
    s, d = os.path.join(src, ".code-index"), os.path.join(dst, ".code-index")
    if os.path.isdir(s) and not os.path.exists(d):
        os.makedirs(d)
        for f in ("index.db", "ctx-cache.json"):
            if os.path.isfile(os.path.join(s, f)):
                shutil.copy2(os.path.join(s, f), os.path.join(d, f))
        pathlib.Path(d, ".gitignore").write_text("*\n")


def seed_build_files(src, dst, paths) -> None:
    """Each worktree builds into its OWN `target/` (a shared one bakes the first checkout's path into test binaries via env!(CARGO_MANIFEST_DIR): later tests fail with NotFound once that worktree is gone, or main's do). A cold build costs ~20 s. Only the project's `seed_build` paths (pipeline.json) are copied (mtime kept), so tests that need a prebuilt output work before the dev builds."""
    for rel in paths:
        f = os.path.join(src, rel)
        if os.path.isfile(f):
            os.makedirs(os.path.dirname(os.path.join(dst, rel)), exist_ok=True)
            shutil.copy2(f, os.path.join(dst, rel))


def copy_mtimes(src, dst) -> None:
    """Give each tracked file of a new worktree the mtime of the same file in the main checkout. A build output linked in from the main checkout (target/) would else look stale next to the fresher sources (web/tests/loader.js checks that)."""
    for rel in worktree_base.git(dst, "ls-files", "-z").split("\0"):
        try:
            st = os.stat(os.path.join(src, rel))
            os.utime(os.path.join(dst, rel), ns=(st.st_atime_ns, st.st_mtime_ns), follow_symlinks=False)
        except OSError:
            pass


def _requirement_steps(root, patterns, python) -> list[tuple[str, list[str]]]:
    """The `worktree_requirements` globs (repo-relative) matched in ROOT -> one `python -m pip install -r` step per requirements file, run with PYTHON (the job venv's python), in glob order, each file once. A glob that matches nothing (a missing file) adds no step."""
    steps, seen = [], set()
    for pat in patterns:
        for f in sorted(glob.glob(os.path.join(root, pat))):
            if os.path.isfile(f) and f not in seen:
                seen.add(f)
                rel = os.path.relpath(f, root)
                steps.append((f"pip install -r {rel}", [python, "-m", "pip", "install", "-r", f]))
    return steps


def run_setup(a_dir, stage, task, root, cfg, clock=time.monotonic, keep=False) -> None:
    """Run the project's `worktree_setup` commands (pipeline.json; sh -c, cwd = the new worktree) in order, then install the `worktree_requirements` files with the job venv's python (`worktree_venv_python`, repo-relative; `python -m pip install -r`). The first failure removes the fresh worktree and raises with its output tail, so no dev starts in a half-ready one (KEEP: a repair of an existing worktree, never removed). Each command or install logs an `EV_SETUP` metrics line with its exit code and seconds (CLOCK = the time source)."""
    venv_python = os.path.join(root, cfg.get("worktree_venv_python") or PROJECT_DEFAULTS["worktree_venv_python"])
    steps = [(cmd, ["sh", "-c", cmd]) for cmd in cfg.get("worktree_setup") or []]
    steps += _requirement_steps(root, cfg.get("worktree_requirements") or [], venv_python)
    limit = float(cfg.get("worktree_setup_timeout") or PROJECT_DEFAULTS["worktree_setup_timeout"])  # a cfg without the key (older callers) gets the default
    metrics = os.path.join(os.path.abspath(a_dir), WORK_DIR, stage, METRICS_LOG)
    for cmd, argv in steps:
        t0, rc = clock(), None
        try:
            r = subprocess.run(argv, cwd=root, capture_output=True, text=True, timeout=limit, check=False)
            rc = r.returncode
            why = f"exit {r.returncode}: {(r.stdout + r.stderr).strip()[-300:]}" if r.returncode else ""
        except subprocess.TimeoutExpired:
            why = f"timed out after {limit:.0f}s"
        except OSError as ex:  # e.g. the job venv python is missing: the setup fails, it does not crash
            why = f"could not run: {ex}"
        try:  # a timing line is best effort: an unwritable stage dir must not fail the setup
            util.append_jsonl(metrics, {"ev": EV_SETUP, "ts": util.now(), "stage": stage, "for": task, "cmd": cmd, "rc": rc, "seconds": round(clock() - t0, 1)})
        except OSError as ex:
            util.swallowed("worktree._run_setup", ex)
        if why:
            if keep:
                raise RuntimeError(f"worktree_setup `{cmd}` failed in the worktree of {task} ({why}); the worktree was kept")
            worktree_merge.remove(a_dir, stage, task, force=True)
            raise RuntimeError(f"worktree_setup `{cmd}` failed in the new worktree of {task} ({why}); the worktree was removed")


def repair_env(a_dir, stage, task) -> None:
    """Rerun the `worktree_setup` commands in the existing job worktree of TASK (one environment repair; the worktree is kept on failure)."""
    cfg, _repo, root, _branch = worktree_base.layout(a_dir, stage, task)
    run_setup(a_dir, stage, task, root, cfg, keep=True)
