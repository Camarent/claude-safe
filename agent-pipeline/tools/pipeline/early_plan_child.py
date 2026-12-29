"""`cs-wave plan-early --feature F --phase P --commit C --dir D`: the early planner child. It plans one phase of a big plan beside the run,
from the code at commit C (an early_plan_tree), under the plan run lock of the repo.

The phase's early plan record (early_plan_state) is set to planned when the plan has no problems, else failed. A refused lock or a raised
error sets failed. When the record was removed meanwhile (the phase started without it), the child writes no status."""

import argparse
import copy
import os
import time
from collections.abc import Callable
from functools import partial

from . import early_plan_state, early_plan_tree, metrics, plan_run_lock
from . import plan_files as pf
from .configuration import (
    EARLY_PLAN_EVENT,
    EARLY_PLAN_FAILED,
    EARLY_PLAN_PLANNED,
    EARLY_PLAN_SUBCOMMAND,
    project,
    repo_dir,
)
from .ctx import Ctx
from .run import Run
from .util import default_dir, swallowed

PlanPhase = Callable[[argparse.Namespace, dict], list[str]]  # cli_feature.plan_phase: (args, phase row) -> problems


def _phase_named(a):
    """-> the Plan.md row of the phase named by A.phase; None when the plan has no such phase."""
    return next((p for p in pf.read_phases(a) if p["dir"] == a.phase), None)


def _plan_in_tree(a, repo, phase, plan: PlanPhase) -> list[str]:
    """Plan PHASE with the session cwd at the tree of REPO at A.commit; -> the problems list of cli_feature.plan_phase."""
    with early_plan_tree.early_plan_tree(repo, a.commit, workspace=a.dir) as cwd:
        in_tree = copy.copy(a)
        in_tree.dir = cwd
        return plan(in_tree, phase)


def _plan_under_lock(a, repo, phase, plan: PlanPhase) -> str:
    """-> the early plan status of PHASE. Takes the plan run lock of REPO first: a refused lock starts no session and gives failed.
    The lock is released on every exit that holds it; a raised error goes to the caller."""
    refusal = plan_run_lock.take(repo, a.feature)
    if refusal is not None:
        print(refusal, flush=True)
        return EARLY_PLAN_FAILED
    try:
        probs = _plan_in_tree(a, repo, phase, plan)
    finally:
        plan_run_lock.release(repo)
    return EARLY_PLAN_PLANNED if not probs else EARLY_PLAN_FAILED


def _plan_named_phase(a, plan: PlanPhase) -> tuple[dict | None, str]:
    """-> (the Plan.md row of A.phase, its early plan status). An unknown phase or a raised error gives failed; the row is None when not read."""
    phase = None
    try:
        phase = _phase_named(a)
        if phase is None:
            print(f"early plan: no phase {a.phase} in the plan of {a.feature}", flush=True)
            return None, EARLY_PLAN_FAILED
        return phase, _plan_under_lock(a, repo_dir(a.dir, project(a.dir)), phase, plan)
    except Exception as ex:  # noqa: BLE001  # KEEP: the early plan is best effort; the error gives failed and the phase plans again at its start
        swallowed("early_plan_child.plan", ex)
        return phase, EARLY_PLAN_FAILED


def _write_status(folder, a, phase, status) -> None:
    """Write the record of PHASE in FOLDER with STATUS, unless the record was removed meanwhile (then nothing is written)."""
    if not early_plan_state.holds_record(folder):
        return
    state = early_plan_state.EarlyPlanState(
        planned_from=a.commit,
        digest=early_plan_state.row_digest(phase or {}),
        status=status,
        planner_pid=os.getpid(),
    )
    early_plan_state.write_record(folder, state)


def run_early_plan(a, plan: PlanPhase) -> int:
    """Plan the phase A.phase beside the run and record the status. -> 0 when planned, else 1."""
    folder = os.path.join(pf.feature_dir(a), "phases", a.phase)
    run = Ctx(Run(stage=a.feature, dir=a.dir, session=getattr(a, "session", None)))
    cost0 = metrics.session_totals(run.metrics)[1]
    t0 = time.time()
    phase, status = _plan_named_phase(a, plan)
    try:
        _write_status(folder, a, phase, status)
    except Exception as ex:  # noqa: BLE001  # KEEP: a record that cannot be written is reported by the event and the exit code
        swallowed("early_plan_child.status", ex)
        status = EARLY_PLAN_FAILED
    cost = metrics.session_totals(run.metrics)[1] - cost0
    metrics.event(run, EARLY_PLAN_EVENT, phase=a.phase, commit=a.commit, status=status, seconds=int(time.time() - t0), cost_usd=round(cost, 4))
    return 0 if status == EARLY_PLAN_PLANNED else 1


def add_plan_early_command(sub, plan: PlanPhase) -> None:
    """Register the `plan-early` subcommand on the wave parser SUB; PLAN is cli_feature.plan_phase (injected: this module cannot import cli_feature)."""
    p = sub.add_parser(EARLY_PLAN_SUBCOMMAND)
    p.add_argument("--feature", required=True)
    p.add_argument("--phase", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--dir", default=default_dir())
    p.set_defaults(fn=partial(run_early_plan, plan=plan))
