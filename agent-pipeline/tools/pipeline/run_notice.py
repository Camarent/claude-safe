"""The run notice of a driver run: one start and one end message to the project's sender, sent by the process that runs the driver.

driver_run wraps the whole entry script (the fixer launch and the in-process main). The first process of a run writes its pid and start time into the ENV_RUN_NOTICE marker and sends the start. The end cost is the batch cost of the feature folder of the run (all its stages and phases), read at the end, with no start cost subtracted. A restart of the same pid (a re-exec) sends no second start; a child with another pid (the fixer child) sends nothing, its parent reports. The end is sent only when the run exits 0 (done); a blocked exit, an exception or a SystemExit with another code sends no end. Every error of the notice is logged by class and never changes the exit code.

planner_run wraps the plan entry script the same way, for a plan `run` call only: no start, one end message (planned, or plan
failed) at the end, none inside a loop batch.

A run or plan started inside an agent session (ENV_AGENT_SESSION) sends nothing: only the owner's own runs report.
"""

import argparse
import json
import logging
import os
from collections.abc import Callable, Mapping, MutableMapping
from contextlib import AbstractContextManager, ExitStack, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple, NoReturn

from . import entry, task_text, webskip
from . import plan_files as pf
from .backlog_checks import launch_refused
from .backlog_message import RunEnd, batch_cost, run_end_message, start_message
from .backlog_send import SECRET_KEYS, Post, Sender, make_sender, read_secrets
from .configuration import (
    BACKLOG_LOOP_DEFAULT,
    BACKLOG_LOOP_KEY,
    BACKLOG_LOOP_SENDER_KEY,
    BACKLOG_SENDER_TELEGRAM,
    BACKLOG_TELEGRAM_MAX_CHARS,
    BLOCKED_FILE,
    ENV_AGENT_SESSION,
    ENV_BACKLOG_BATCH,
    ENV_RUN_NOTICE,
    EXIT_LIMIT,
    EXIT_OK,
    GAPS_FILE,
    LIVE_LOG_FILE,
    PHASES_DIR,
    RUN_NOTICE_FILE,
    WORK_DIR,
)
from .configuration.project import project as project_config
from .run import Run
from .run_state import merge_state
from .util import default_dir, read_text

logger = logging.getLogger(__name__)

RUN_CMD = "run"  # the subcommand of a run: NAME (the feature entry) or --stage STAGE
FEATURE_CMD = "feature"  # the subcommand of a feature run: --feature F
NOTICE_CMDS = (RUN_CMD, FEATURE_CMD)  # the subcommands that report a run; every other call runs unchanged
DIR_OPT = "--dir"  # the option naming the project folder (only its value is read here)
DONE_RESULT = "done"  # the result word of an end message when the run exits 0
UNCAUGHT_EXIT = 1  # the exit code of a run that raised an exception (the interpreter's own code)
NO_BLOCK_LINE = "no block file written since the start"  # the summary when no block file is newer than the start
EXIT_LINE = "exit code {code}"  # the first summary line of a blocked end: the exit code of the run
PLANNED_RESULT = "planned"  # the result word of a plan end message when the plan is written (exit 0, or EXIT_LIMIT with gaps)
PLAN_FAILED_RESULT = "plan failed"  # the result word of a plan end message for any other exit
TASKS_LINE = "Tasks: {count}"  # the summary line of a planned plan: its task count
PHASE_LINE = "{name}: {count} tasks"  # the summary line of a planned phase: its folder name and its task count
PHASE_ESTIMATE_LINE = "{name}: {count} tasks (estimated)"  # the summary line of a phase not planned yet: the architect's estimate
PHASE_POSITION_LINE = "Phase {index}/{total}: {name}"  # the summary line of a phase run: which phase of the feature it is
GAPS_LINE = "Gaps: {count}"  # the summary line of a plan that ends with gaps left: the gap count of GAPS_FILE
GAPS_HEADER = "GAPS:"  # the first line of GAPS_FILE; it is no gap

SenderFor = Callable[[str], Sender | None]  # the sender of the project folder, or None when nothing is sent
Clock = Callable[[], datetime]  # the current time, aware, in UTC
CostOf = Callable[[Path], float]  # the USD of the metrics below a folder (batch_cost)
LiveFor = Callable[[str], AbstractContextManager[object]]  # the scope that copies the run's output into the live log at a path (live_log.tee_output)


class _NoticeArgsError(Exception):
    """The arguments of a run call that the notice cannot read; the call runs unchanged."""


class _Parser(argparse.ArgumentParser):
    """An argument parser that raises instead of exiting the process."""

    def error(self, message: str) -> NoReturn:
        raise _NoticeArgsError(message)


class _Marker(NamedTuple):
    """The ENV_RUN_NOTICE marker: the pid of the run and its start time. A third field written by older code is ignored."""

    pid: int
    start: datetime


def utc_now() -> datetime:
    """-> the current time, aware, in UTC. The composition root passes this as the clock."""
    return datetime.now(UTC)


def _marker_text(pid: int, start: datetime) -> str:
    """-> the marker value `pid start`: the pid and the ISO start time."""
    return f"{pid} {start.isoformat()}"


def _marker_of(value: str | None) -> _Marker | None:
    """-> the marker that `value` holds, or None when it is missing or not a marker. Fields after the start are ignored."""
    if not value:
        return None
    try:
        pid, start, *_ = value.split(" ")
        return _Marker(int(pid), datetime.fromisoformat(start))
    except ValueError:
        return None


def _run_name(ns: argparse.Namespace) -> str | None:
    """-> the name a run call names: NAME or STAGE, one of them only, a feature (not a phase) for NAME; None for a call that names nothing or both."""
    if bool(ns.name) == bool(ns.stage):
        return None
    name = ns.name or ns.stage
    if ns.name and entry.PHASES_SEP in ns.name:
        return None
    return name


def call_of(args: list[str]) -> tuple[str, str] | None:
    """-> (name, absolute project folder) of a run or feature call that starts a run. None for a status or metrics call, a dry run, a call with no name, or arguments the notice cannot read."""
    if not args or args[0] not in NOTICE_CMDS:
        return None
    parser = _Parser(add_help=False)
    if args[0] == RUN_CMD:
        parser.add_argument("name", nargs="?")
        parser.add_argument("--stage")
    else:
        parser.add_argument("--feature", required=True)
    parser.add_argument(DIR_OPT)
    entry.add_run_flags(parser)
    try:
        ns = parser.parse_args(args[1:])
    except _NoticeArgsError:
        return None
    if ns.dry_run:
        return None
    name = ns.feature if args[0] == FEATURE_CMD else _run_name(ns)
    if not name:
        return None
    return name, os.path.abspath(getattr(ns, "dir", None) or default_dir())


def folder_of(work_dir: str, name: str) -> str:
    """-> the stage folder of a run name: the feature folder, or the phase folder of `F/phases/NN`."""
    return os.path.join(work_dir, WORK_DIR, name)


def _task_folders(work_dir: str, name: str) -> tuple[list[str], int]:
    """-> (the task folders of the run, the estimated tasks of the phases not yet planned). A phase name, a stage without phases and a feature with no Plan.md count their own folder; a feature counts its planned phase folders."""
    root = folder_of(work_dir, name)
    if entry.PHASES_SEP in name:
        return [root], 0
    phases = pf.read_phases(Run(dir=work_dir, feature=name))
    if not phases:
        return [root], 0
    planned: list[str] = []
    estimate = 0
    for phase in phases:
        folder = os.path.join(root, PHASES_DIR, phase["dir"])
        if task_text.task_ids(folder):
            planned.append(folder)
        else:
            estimate += phase["tasks"]
    return planned, estimate


def _titles(folders: list[str]) -> list[str]:
    """-> the title of every task file of FOLDERS: its first line without the heading marks, or the task id when that line is empty."""
    titles: list[str] = []
    for folder in folders:
        for tid in task_text.task_ids(folder):
            first = Path(folder, f"{tid}.md").read_text(encoding="utf-8").splitlines()[:1]
            titles.append(first[0].lstrip("# ").strip() if first and first[0].strip() else tid)
    return titles


def _newest_block_line(root: str, since: datetime) -> str:
    """-> the first line of the newest BLOCKED.md below ROOT written at or after SINCE; NO_BLOCK_LINE when there is none."""
    if not os.path.isdir(root):
        return NO_BLOCK_LINE
    fresh = [p for p in Path(root).rglob(BLOCKED_FILE) if datetime.fromtimestamp(p.stat().st_mtime, UTC) >= since]
    if not fresh:
        return NO_BLOCK_LINE
    newest = max(fresh, key=lambda p: p.stat().st_mtime)
    lines = newest.read_text(encoding="utf-8").splitlines()
    return lines[0] if lines else NO_BLOCK_LINE


def _exit_code(value: object) -> int:
    """-> the exit code of a SystemExit value: None is 0, an int is itself, any other value exits 1 (as the interpreter does)."""
    if value is None:
        return 0
    if isinstance(value, int):
        return value
    return UNCAUGHT_EXIT


def notify_send(send: Sender | None, build: Callable[[], str]) -> bool:
    """Build the text and send it through SEND when there is a sender.

    -> True when it was sent. A failure of either is logged by error class only: the notice never stops the run.
    """
    if send is None:
        return False
    try:
        return bool(send(build()))
    except Exception as err:  # noqa: BLE001  # KEEP: the notice must not change the run; any error is logged by its class only
        logger.error("run notice failed: %s", type(err).__name__)
        return False


def run_state_path(work_dir: str, name: str) -> str:
    """-> the path of the start-notice state file of the run NAME, in its run folder (the folder of the live log)."""
    return os.path.join(folder_of(work_dir, entry.name_of_stage(name)), RUN_NOTICE_FILE)


def _already_started(state_path: str) -> bool:
    """-> True when the run has sent its start earlier: its state file exists.

    A file that cannot be read or parsed also counts as started (nothing is sent); the error is logged by class.
    """
    if not os.path.exists(state_path):
        return False
    try:
        json.loads(read_text(state_path))
    except (OSError, ValueError) as err:  # KEEP: a bad state file must not send a second start or stop the run; logged by class only
        logger.error("run notice state unreadable: %s", type(err).__name__)
    return True


def _write_started(state_path: str, start: datetime) -> None:
    """Write the start time into the run-notice state file of a run. The block digest kept in the file stays."""
    merge_state(state_path, {"started": start.isoformat()})


def _clear_started(state_path: str) -> None:
    """Remove the start-notice state file of a run that exited 0, so its next run sends a start again. A failed removal is logged by class only."""
    try:
        Path(state_path).unlink(missing_ok=True)
    except OSError as err:  # KEEP: the state file must not change the run; an undeletable file is logged by class only
        logger.error("run notice state remove failed: %s", type(err).__name__)


def _start_cost(work_dir: str, cost_of: CostOf) -> float:
    """-> the batch cost at the start of the run in WORK_DIR; 0.0 when it cannot be read (logged by error class only, the run goes on)."""
    try:
        return cost_of(Path(work_dir))
    except Exception as err:  # noqa: BLE001  # KEEP: the notice must not change the run; any error is logged by its class only
        logger.error("run notice cost failed: %s", type(err).__name__)
        return 0.0


def _start_text(work_dir: str, name: str, log_path: str | None) -> str:
    """-> the start message of the run NAME in WORK_DIR: the project, the name, the task count and, with LOG_PATH, the tail command of the live log."""
    titles, estimate = _task_folders_titles(work_dir, name)
    return start_message(os.path.basename(work_dir), name, len(titles) + estimate, BACKLOG_TELEGRAM_MAX_CHARS, log_path)


def _open_live_log(work_dir: str, name: str) -> str | None:
    """-> the absolute path of the live log file of the run NAME, created empty in its run folder; None (nothing created) when that folder does not exist."""
    folder = folder_of(work_dir, entry.name_of_stage(name))
    if not os.path.isdir(folder):
        return None
    path = os.path.join(folder, LIVE_LOG_FILE)
    try:
        Path(path).touch()
    except OSError as err:  # KEEP: the live log must not change the run; an unwritable folder is logged by class only
        logger.error("run live log file failed: %s", type(err).__name__)
        return None
    return path


def _enter_live(stack: ExitStack, live: LiveFor, path: str) -> None:
    """Enter the live scope of PATH on STACK; a scope that cannot start is logged by class and the run goes on."""
    try:
        stack.enter_context(live(path))
    except Exception as err:  # noqa: BLE001  # KEEP: the live log must not change the run; any error is logged by its class only
        logger.error("run live log failed: %s", type(err).__name__)


def _task_folders_titles(work_dir: str, name: str) -> tuple[list[str], int]:
    """-> (the task titles of the run, the estimated tasks of the unplanned phases)."""
    folders, estimate = _task_folders(work_dir, name)
    return _titles(folders), estimate


def _end_text(work_dir: str, name: str, start: datetime, now: Clock, cost_of: CostOf) -> str:
    """-> the done end message of the run NAME with the task titles. The cost is the batch cost of the feature folder of NAME at the end, the whole of it."""
    seconds = (now() - start).total_seconds()
    cost = cost_of(Path(folder_of(work_dir, entry.name_of_stage(name))))
    folders, _ = _task_folders(work_dir, name)
    stages = dict.fromkeys(
        [name, *(os.path.relpath(folder, os.path.join(work_dir, WORK_DIR)) for folder in folders)]
    )  # the feature and each planned phase stage
    skipped = dict.fromkeys(
        line for stage in stages for line in webskip.skips(work_dir, stage)
    )  # the UNVERIFIED-WEB lines: a browser check the run did not make is said at its end
    end = RunEnd(os.path.basename(work_dir), name, DONE_RESULT, seconds, cost, tuple(_titles(folders)) + tuple(skipped))
    return run_end_message(end, BACKLOG_TELEGRAM_MAX_CHARS)


def _begin_run(
    environ: MutableMapping[str, str],
    work_dir: str,
    name: str,
    sender: Sender | None,
    now: Clock,
) -> tuple[datetime, str | None, bool]:
    """-> (start time, live log path, start sent) of the first process of the run NAME.

    Sets the ENV_RUN_NOTICE marker in ENVIRON. A batch, and a launch that will be refused, sends nothing and opens no live log. A run whose state file says it started
    sends no second start. The state file is written only after a sent start, and only when the run folder exists.
    """
    start = now()
    environ[ENV_RUN_NOTICE] = _marker_text(os.getpid(), start)
    if environ.get(ENV_BACKLOG_BATCH):
        return start, None, False
    if launch_refused(work_dir, folder_of(work_dir, entry.name_of_stage(name)), None):  # the run that holds the lock has sent its own start
        return start, None, False
    log_path = _open_live_log(work_dir, name)
    state_path = run_state_path(work_dir, name)
    if _already_started(state_path):
        return start, log_path, False
    sent = notify_send(sender, lambda: _start_text(work_dir, name, log_path))
    if sent and os.path.isdir(folder_of(work_dir, entry.name_of_stage(name))):
        _write_started(state_path, start)
    return start, log_path, sent


def driver_run(
    args: list[str],
    environ: MutableMapping[str, str],
    run: Callable[[], int],
    send: SenderFor,
    now: Clock,
    cost_of: CostOf = batch_cost,
    live: LiveFor = lambda _path: nullcontext(),
) -> int:
    """-> the exit code of RUN, the whole entry script, with one start message for a run ARGS names and one end message when it exits 0 (done). A blocked exit (any other code, or an exception) sends no end message. The start sets the ENV_RUN_NOTICE marker (its pid and start time) in ENVIRON for the child processes; `send` gives the sender of the folder of the run (None: nothing is sent). The end cost is the batch cost of the feature folder of the run at the end, with no start cost subtracted: it counts every stage and phase of the feature, earlier runs included. A marker of another pid means a child: it runs without a notice. A batch (ENV_BACKLOG_BATCH) sends neither start nor end: the loop sends its own start and end. The first process of a run with a run folder copies its output into the run's live log file through LIVE, the scope the start message names; a batch, a child or a restart of the same pid opens none."""
    call = call_of(args)
    marker = _marker_of(environ.get(ENV_RUN_NOTICE))
    if call is None or environ.get(ENV_AGENT_SESSION) or (marker is not None and marker.pid != os.getpid()):
        return run()
    name, work_dir = call
    sender = send(work_dir)
    log_path: str | None = None
    state_path = run_state_path(work_dir, name)
    run_folder = folder_of(work_dir, entry.name_of_stage(name))
    start_sent = False
    if marker is None:
        start, log_path, start_sent = _begin_run(environ, work_dir, name, sender, now)
    else:
        start = marker.start
    code = UNCAUGHT_EXIT
    try:
        with ExitStack() as stack:
            if log_path is not None:
                _enter_live(stack, live, log_path)
            code = run()
        return code
    except SystemExit as err:
        code = _exit_code(err.code)
        raise
    finally:
        if not environ.get(ENV_BACKLOG_BATCH):
            if code == EXIT_OK:
                _clear_started(state_path)
                notify_send(sender, lambda: _end_text(work_dir, name, start, now, cost_of))
            elif start_sent and os.path.isdir(run_folder):
                _write_started(state_path, start)


def _plan_call_of(args: list[str]) -> tuple[str, str] | None:
    """-> (feature, absolute project folder) of a plan `run` call that is not a dry run. None for any other plan command, a dry run, a call with no feature, or arguments the notice cannot read."""
    if not args or args[0] != RUN_CMD:
        return None
    parser = _Parser(add_help=False)
    parser.add_argument("--feature", required=True)
    parser.add_argument(DIR_OPT)
    parser.add_argument("--dry-run", action="store_true")
    try:
        ns, _ = parser.parse_known_args(args[1:])  # the other run options (model, prompt file, ...) do not change the notice
    except _NoticeArgsError:
        return None
    if ns.dry_run:
        return None
    return ns.feature, os.path.abspath(getattr(ns, "dir", None) or default_dir())


def _gap_count(folder: str) -> int:
    """-> the gap lines of GAPS_FILE in FOLDER: its non-blank lines but the GAPS_HEADER line; 0 when the file is missing."""
    path = Path(folder, GAPS_FILE)
    if not path.is_file():
        return 0
    lines = [line.strip() for line in path.read_text(encoding="utf-8", errors="replace").splitlines()]
    return len([line for line in lines if line and line != GAPS_HEADER])


def _phase_lines(work_dir: str, name: str) -> tuple[str, ...]:
    """-> the summary lines of the phases of the feature of NAME.

    One line per phase with its task count (estimated when the phase has no task file yet); for a phase run a first
    line with its position N/M. () for a feature without phases.
    """
    feature, _, phase_name = name.partition(entry.PHASES_SEP)
    phases = pf.read_phases(Run(dir=work_dir, feature=feature))
    if not phases:
        return ()
    root = folder_of(work_dir, feature)
    lines: list[str] = []
    for phase in phases:
        task_ids = task_text.task_ids(os.path.join(root, PHASES_DIR, phase["dir"]))
        if task_ids:
            lines.append(PHASE_LINE.format(name=phase["dir"], count=len(task_ids)))
        else:
            lines.append(PHASE_ESTIMATE_LINE.format(name=phase["dir"], count=phase["tasks"]))
    dirs = [phase["dir"] for phase in phases]
    if phase_name in dirs:
        lines.insert(0, PHASE_POSITION_LINE.format(index=dirs.index(phase_name) + 1, total=len(dirs), name=phase_name))
    return tuple(lines)


def _plan_end_text(work_dir: str, name: str, start: datetime, start_cost: float, now: Clock, cost_of: CostOf, code: int) -> str:
    """-> the end message of the plan NAME: planned with its phase lines and task count (and its gap count when EXIT_LIMIT), else plan failed with the first line of the newest block file since the start, or the exit code when there is none."""
    seconds = (now() - start).total_seconds()
    cost = cost_of(Path(work_dir)) - start_cost
    folder = folder_of(work_dir, name)
    if code in (EXIT_OK, EXIT_LIMIT):
        titles, estimate = _task_folders_titles(work_dir, name)
        summary: tuple[str, ...] = (*_phase_lines(work_dir, name), TASKS_LINE.format(count=len(titles) + estimate))
        if code == EXIT_LIMIT:
            summary = (*summary, GAPS_LINE.format(count=_gap_count(folder)))
        result = PLANNED_RESULT
    else:
        block = _newest_block_line(folder, start)
        summary = (block,) if block != NO_BLOCK_LINE else (EXIT_LINE.format(code=code),)
        result = PLAN_FAILED_RESULT
    end = RunEnd(os.path.basename(work_dir), name, result, seconds, cost, summary)
    return run_end_message(end, BACKLOG_TELEGRAM_MAX_CHARS)


def planner_run(
    args: list[str],
    run: Callable[[], int],
    send: SenderFor,
    now: Clock,
    cost_of: CostOf = batch_cost,
    environ: Mapping[str, str] = MappingProxyType({}),
) -> int:
    """-> the exit code of RUN, the planner's main, with one end message for a plan `run` call ARGS names (not a dry run). The planner sends no start; the end is sent when run ends, also after an exception or SystemExit. Silent in a batch: when ENV_BACKLOG_BATCH is set in ENVIRON, no end message is sent (the planner's default; the loop does not ask for it). Changing that one condition in this function reverses it. `send` gives the sender of the project folder (None: nothing is sent)."""
    call = _plan_call_of(args)
    if call is None:
        return run()
    name, work_dir = call
    sender = None if environ.get(ENV_BACKLOG_BATCH) or environ.get(ENV_AGENT_SESSION) else send(work_dir)
    start, start_cost = now(), _start_cost(work_dir, cost_of)
    code = UNCAUGHT_EXIT
    try:
        code = run()
        return code
    except SystemExit as err:
        code = _exit_code(err.code)
        raise
    finally:
        notify_send(sender, lambda: _plan_end_text(work_dir, name, start, start_cost, now, cost_of, code))


def make_notice_sender(work_dir: str, secrets_path: Path, post: Post) -> Sender | None:
    """-> the sender of the project at WORK_DIR, from its backlog_loop sender setting. None when the Telegram secrets lack a key (nothing sent, nothing logged) or when the setting, the plan or the secrets file cannot be read (logged by error class only)."""
    try:
        setting = project_config(Path(work_dir)).get(BACKLOG_LOOP_KEY, BACKLOG_LOOP_DEFAULT)[BACKLOG_LOOP_SENDER_KEY]
        if setting == BACKLOG_SENDER_TELEGRAM and not all(read_secrets(secrets_path).get(key) for key in SECRET_KEYS):
            return None
        return make_sender(setting, secrets_path, post)
    except Exception as err:  # noqa: BLE001  # KEEP: the notice must not change the run; any error is logged by its class only
        logger.error("run notice off: %s", type(err).__name__)
        return None
