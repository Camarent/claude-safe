"""Recheck of the early plan at phase start: keep the plan, replan only the touched tasks, or discard it and plan the phase from scratch.

Called by cli_feature._run_phase when the stage folder holds an early plan record. The record is removed on every path: a kept or replanned
plan leaves no record, a discarded one moves the root plan files away (plan_backup.backup_root_plan) so the phase plans again. No path marks
a phase done or blocks it. Every seam (clock, sleep, pid checks, git, checks, architect session) is injected through Seams."""

import contextlib
import fnmatch
import os
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass

from . import claude, early_plan_state, gitx, lang_tests, plan_check, plan_check_stage, scratch
from . import plan_files as pf
from . import session as session_mod
from .briefs_leads import PATTERN_RE
from .configuration import (
    EARLY_PLAN_PLANNED,
    EARLY_PLAN_PLANNING,
    EARLY_PLAN_POLL_S,
    TASKS_FILE,
    WORK_DIR,
    project,
    repo_dir,
    work_branch,
)
from .configuration.languages import CODE_EXTS, OTHER_CODE_EXTS
from .plan_backup import backup_root_plan
from .plan_testcmd import test_values
from .util import read_text, swallowed

CODE_SUFFIXES = tuple(f".{ext}" for ext in (*CODE_EXTS, *OTHER_CODE_EXTS))  # a word of a Test line that ends so names a file


@dataclass(frozen=True, slots=True)
class Seams:
    """The outside world of one recheck. Real ones come from real_seams; tests pass fakes."""

    alive: Callable[[int], bool]  # True while the pid runs
    reap: Callable[[int], None]  # collect the pid when it is an exited child of this process, so alive reads it as gone
    kill_group: Callable[[int], None]  # kill the process group of the pid (the planner leads its own)
    changed: Callable[[str], list[str] | None]  # files changed from the commit to the stage branch head; None when the commit is unknown
    check: Callable[[str], list[str]]  # the error problems of plan_check_stage.check_stage on the folder; [] = green
    replan: Callable[[str, list[str], list[str]], None]  # (folder, touched task ids, changed files): one architect session; raises on error
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    timeout: Callable[[], float] = claude.default_timeout  # the session limit: how long a live planner may run at phase start


def recheck(phase: dict, folder: str, seams: Seams) -> None:
    """Settle the early plan record of phase FOLDER (row PHASE) before the phase starts. No record: nothing changes."""
    record = early_plan_state.read_record(folder)
    if record is None:
        return
    if record.status == EARLY_PLAN_PLANNING:
        record = _await_planner(folder, record.planner_pid, seams)
    if record is None or record.status != EARLY_PLAN_PLANNED or record.digest != early_plan_state.row_digest(phase):
        discard(folder)  # the Plan.md row changed, the plan failed or never finished, or the record is unreadable
        return
    _keep_or_replan(folder, record, seams)


def _await_planner(folder: str, pid: int, seams: Seams) -> early_plan_state.EarlyPlanState | None:
    """Wait for the planner PID the planning record names (0: none was started), up to the session limit; -> the record it left, None when
    that planner is not alive or the wait ran out (the planner group is then killed)."""

    def alive() -> bool:
        seams.reap(pid)  # an exited child of this driver is a zombie until polled: reap it, or it reads as alive
        return seams.alive(pid)

    if not pid or not alive():
        return None  # no live planner: the planning record is a failed plan (the driver restarted mid-plan)
    deadline = seams.clock() + seams.timeout()
    while alive():
        if seams.clock() >= deadline:
            seams.kill_group(pid)
            return None
        seams.sleep(EARLY_PLAN_POLL_S)
    return early_plan_state.read_record(folder)


def _keep_or_replan(folder: str, record: early_plan_state.EarlyPlanState, seams: Seams) -> None:
    """A planned record for the current row: keep the plan when no task reads or edits a changed file (_touched) and the checks are green, else
    replan the touched tasks in one session and keep the result only when the checks are green."""
    changed = seams.changed(record.planned_from)
    if changed is None:
        discard(folder)  # the recorded commit is unknown to git, so the changed files cannot be compared
        return
    ids = [e["id"] for e in pf.read_entries(folder)]
    touched = [tid for tid in ids if _touched(read_text(os.path.join(folder, f"{tid}.md")), changed)]
    if not touched:
        _settle(folder, seams)  # no task file overlaps the changed files: the plan stays when the checks are green
        return
    early_plan_state.write_record(
        folder,
        early_plan_state.EarlyPlanState(planned_from=record.planned_from, digest=record.digest, status=EARLY_PLAN_PLANNING, planner_pid=os.getpid()),
    )
    try:
        seams.replan(folder, touched, changed)  # one architect session, briefed with the touched task ids only
    except Exception as ex:  # noqa: BLE001  # KEEP: a failed replan falls back to planning the phase at its start, the phase is not blocked
        swallowed("early_plan_recheck.replan", ex)
        discard(folder)  # the replan session raised
        return
    _settle(folder, seams)


def _settle(folder: str, seams: Seams) -> None:
    """Keep the plan when the checks are green (the record goes), else discard it."""
    if seams.check(folder):
        discard(folder)  # the checks are red after the replan or without one
        return
    os.remove(early_plan_state.record_path(folder))


def _touched(text: str, changed: list[str]) -> bool:
    """True when the task file TEXT rests on a file of CHANGED: a predicted path, the Pattern file, an input, or a test file of its Test and
    Affected tests lines."""
    inputs = [i.rsplit(":", 1)[-1] for i in pf.task_inputs(text)]  # `after:task-N:<path>` names the path last
    if _overlaps([*pf.paths_in(text), *PATTERN_RE.findall(text), *inputs], changed):
        return True
    lines = [*test_values(text), pf.task_affected_tests(text)]
    names = {w.strip("`'\",.;") for line in lines for w in line.split()}
    units = [u for line in test_values(text) for u in lang_tests.units_named(line.strip("` "))]
    return any(_names_test(os.path.normpath(n), c) for n in [*names, *units] if n.endswith(CODE_SUFFIXES) for c in changed) or _overlaps(units, changed)


def _names_test(name: str, path: str) -> bool:
    """True when the test file NAME (a path, a bare file name or a pattern, relative to any folder) names the changed file PATH."""
    return fnmatch.fnmatchcase(path, name) or fnmatch.fnmatchcase(path, "*/" + name)


def _overlaps(paths: list[str], changed: list[str]) -> bool:
    """True when a predicted path equals a changed file or is a folder that holds one (folder prefixes count)."""
    for p in paths:
        prefix = p if p.endswith("/") else p + "/"
        if any(c == p or c.startswith(prefix) for c in changed):
            return True
    return False


def discard(folder: str) -> None:
    """Move the root plan files of FOLDER away into a backup, then remove the early plan record: the phase plans again at its start."""
    backup_root_plan(folder)
    if os.path.exists(early_plan_state.record_path(folder)):
        os.remove(early_plan_state.record_path(folder))


def real_seams(a, reap: Callable[[int], None]) -> Seams:
    """The seams of a real run: the process group kill, git, check_stage and one architect session; REAP collects the planner children."""
    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)
    branch = work_branch(cfg, a.feature)
    return Seams(
        alive=scratch.pid_alive,
        reap=reap,
        kill_group=_kill_group,
        changed=lambda commit: _changed_since(repo, branch, commit),
        check=lambda folder: plan_check.errors_of(plan_check_stage.check_stage(folder)[1]),
        replan=lambda folder, ids, files: _replan(a, folder, ids, files),
    )


def _kill_group(pid: int) -> None:
    """SIGKILL the process group of PID (the planner starts its own session); a group that is already gone is left alone."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pid, signal.SIGKILL)


def _changed_since(repo: str, branch: str, commit: str) -> list[str] | None:
    """-> the files changed from COMMIT to the head of BRANCH (no rename detection); None when COMMIT is unknown or git fails."""
    if gitx.run(repo, "cat-file", "-e", f"{commit}^{{commit}}").returncode != 0:
        return None
    r = gitx.run(repo, "diff", "--name-only", "--no-renames", commit, branch)
    if r.returncode != 0:
        return None
    return [line for line in r.stdout.splitlines() if line]


def replan_prompt(feature: str, phase_dir: str, ids: list[str], files: list[str]) -> str:
    """-> the brief of the touched-task replan: only the task ids IDS and the changed FILES; every other task file stays as it is."""
    return (
        f"The early plan of phase `{phase_dir}` of {WORK_DIR}/{feature}/ is out of date. These files changed on the stage branch since it was planned: "
        f"{', '.join(files)}. Replan only the task files of these task ids: {', '.join(ids)}. Leave every other task file and its {TASKS_FILE} "
        "entry as it is. Keep the replanned task files consistent with the code now."
    )


def _replan(a, folder: str, ids: list[str], files: list[str]) -> None:
    """One architect session that replans the touched tasks of FOLDER (the phase folder of the run A)."""
    prompt = replan_prompt(a.feature, os.path.basename(folder), ids, files)
    session_mod.session_of(a)(claude.claude_args("architect", None, None, prompt, a.dir), a.dir, None)
