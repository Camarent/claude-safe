"""The early plan trigger: when every task of a phase has merged, start the early plan of the next phase beside the run.

on_closing is the closing hook of cli_wave.cmd_run (it runs before the closing decision starts). It starts nothing unless every
check passes. A start writes the planning record with the stage branch head, spawns one `plan-early` child of the wave command
through the injected Spawner, and returns without waiting. A spawn error writes the failed record and the run goes on.
"""

import os
import subprocess
import sys
from collections.abc import Callable
from functools import partial

from . import cli_wave, driver_reexec, early_plan_state, gitx
from . import plan_files as pf
from .configuration import (
    ARCHITECT,
    EARLY_PLAN_ENTRY,
    EARLY_PLAN_FAILED,
    EARLY_PLAN_LOG,
    EARLY_PLAN_PLANNING,
    EARLY_PLAN_SETTING,
    EARLY_PLAN_SUBCOMMAND,
    MODEL_SONNET,
    PHASES_DIR,
    project,
    repo_dir,
    work_branch,
)
from .ctx import Ctx
from .run import Run
from .util import TOOLS, swallowed

Spawner = Callable[
    [list[str], str], int
]  # starts one child from its argv with its output in the log path, returns its pid at once; raises OSError when the start fails
EARLY_START = {"agent": ARCHITECT, "model": MODEL_SONNET}  # the one architect session an early plan costs: the admission gate counts it


def hook(spawn: Spawner) -> Callable[[Run, Ctx], None]:
    """-> the cmd_run on_closing hook that starts planners through SPAWN (the composition root passes the real spawner)."""
    return partial(on_closing, spawn=spawn)


def spawn_planner(argv: list[str], log: str, track: Callable[[subprocess.Popen], int]) -> int:
    """Start one early planner child in its own session (its pid is its process group); -> the pid. Nothing waits for it: the child's
    Popen goes to TRACK, so the recheck can reap it once it exits.
    Its stdout and stderr append to the file LOG, never the driver's pipe, so a driver exit cannot break the child's writes.
    An OSError from the start (or from opening LOG) goes to on_closing."""
    with open(log, "a", encoding="utf-8") as out:
        return track(subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=out, start_new_session=True))


def _current_and_next(a: Run, phases: list[dict]) -> tuple[dict, dict] | None:
    """-> (the row of the running phase a.stage, the row after it in plan order); None when there is no such row or no phase after it."""
    idx = next((i for i, p in enumerate(phases) if pf.stage_of(a.feature, p) == a.stage), None)
    if idx is None or idx + 1 >= len(phases):
        return None
    return phases[idx], phases[idx + 1]


def _deps_ready(phases: list[dict], current: dict, nxt: dict) -> bool:
    """True when every dependency of NXT is done or is CURRENT: the plan of NXT never waits on a phase that still runs otherwise."""
    for name in nxt["depends"]:
        ref = pf.phase_ref(phases, name)
        if ref is None or (ref["dir"] != current["dir"] and ref["status"] != "done"):
            return False
    return True


def _stage_head(a: Run, cfg: dict) -> str:
    """-> the commit of the work branch of the feature, or "" when the branch does not exist."""
    r = gitx.run(repo_dir(a.dir, cfg), "rev-parse", "--verify", "-q", work_branch(cfg, a.feature))
    return r.stdout.strip() if r.returncode == 0 else ""


def _write(folder: str, commit: str, row: dict, status: str, pid: int) -> None:
    """Write the early plan record of the phase folder FOLDER: planned from COMMIT, the digest of ROW, STATUS, the planner PID (0: none)."""
    early_plan_state.write_record(
        folder,
        early_plan_state.EarlyPlanState(planned_from=commit, digest=early_plan_state.row_digest(row), status=status, planner_pid=pid),
    )


def _argv(a: Run, nxt: dict, commit: str) -> list[str]:
    """-> the command of the planner child: `wave.py plan-early` for the phase NXT at COMMIT."""
    return [
        sys.executable,
        "-I",
        os.path.join(TOOLS, EARLY_PLAN_ENTRY),
        EARLY_PLAN_SUBCOMMAND,
        "--feature",
        a.feature,
        "--phase",
        nxt["dir"],
        "--commit",
        commit,
        "--dir",
        a.dir,
    ]


def _start(a: Run, spawn: Spawner, folder: str, nxt: dict, commit: str) -> None:
    """Write the planning record of NXT, spawn its planner child, then store the child pid in that record. A spawn error writes failed
    and is logged; the run goes on. The pid is stored only while the record still awaits it: a child that already wrote its final
    record keeps that record."""
    os.makedirs(folder, exist_ok=True)
    _write(folder, commit, nxt, EARLY_PLAN_PLANNING, 0)
    try:
        pid = spawn(_argv(a, nxt, commit), os.path.join(folder, EARLY_PLAN_LOG))
    except OSError as ex:
        swallowed("early_plan_trigger.spawn", ex)
        _write(folder, commit, nxt, EARLY_PLAN_FAILED, 0)
        return
    if early_plan_state.awaits_pid(folder):
        _write(folder, commit, nxt, EARLY_PLAN_PLANNING, pid)


def _target(a: Run, phases: list[dict]) -> tuple[dict, str] | None:
    """-> (next phase row, its phase folder) when the next phase may be planned early; None when it may not (finish phase, a dependency
    not done, or the phase already has TASKS.md or a planning record)."""
    pair = _current_and_next(a, phases)
    if pair is None:
        return None
    current, nxt = pair
    if pf.is_finish_dir(nxt["dir"]) or not _deps_ready(phases, current, nxt):
        return None
    folder = os.path.join(pf.feature_dir(a), PHASES_DIR, nxt["dir"])
    if os.path.exists(pf.tasks_path(folder)) or early_plan_state.holds_record(folder):
        return None
    return nxt, folder


def on_closing(a: Run, c: Ctx, spawn: Spawner) -> None:
    """The closing hook: start the early plan of the phase after a.stage when every check passes, else do nothing. Returns without waiting.
    An admitted start counts as one architect session of the run (c.disp, c.sessions)."""
    cfg = project(a.dir)
    if not cfg.get(EARLY_PLAN_SETTING) or driver_reexec.reexec_pending():
        return
    target = _target(a, pf.read_phases(a))
    if target is None:
        return
    nxt, folder = target
    commit = _stage_head(a, cfg)
    if not commit:
        return
    if cli_wave.admit_start(a, c)(EARLY_START) is not None:  # a refused start (limit or budget) prints nothing here and counts nothing
        return
    _start(a, spawn, folder, nxt, commit)
