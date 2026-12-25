"""The run notice of a driver run: one start and one end message to the project's sender, sent by the process that runs the driver.

driver_run wraps the whole entry script (the fixer launch and the in-process main). The first process of a run writes its pid, start time and start cost into the ENV_RUN_NOTICE marker and sends the start. A restart of the same pid (a re-exec) sends no second start; a child with another pid (the fixer child) sends nothing, its parent reports. The end is sent when run ends, also after an exception or SystemExit. Every error of the notice is logged by class and never changes the exit code.
"""

import argparse
import logging
import os
from collections.abc import Callable, MutableMapping
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple, NoReturn

from . import entry, task_text
from . import plan_files as pf
from .backlog_message import RunEnd, batch_cost, run_end_message, start_message
from .backlog_send import SECRET_KEYS, Post, Sender, make_sender, read_secrets
from .configuration import (
    BACKLOG_LOOP_DEFAULT,
    BACKLOG_LOOP_KEY,
    BACKLOG_LOOP_SENDER_KEY,
    BACKLOG_SENDER_TELEGRAM,
    BACKLOG_TELEGRAM_MAX_CHARS,
    BLOCKED_FILE,
    ENV_BACKLOG_BATCH,
    ENV_RUN_NOTICE,
    PHASES_DIR,
    WORK_DIR,
)
from .configuration.project import project as project_config
from .run import Run
from .util import default_dir

logger = logging.getLogger(__name__)

RUN_CMD = "run"  # the subcommand of a run: NAME (the feature entry) or --stage STAGE
FEATURE_CMD = "feature"  # the subcommand of a feature run: --feature F
NOTICE_CMDS = (RUN_CMD, FEATURE_CMD)  # the subcommands that report a run; every other call runs unchanged
DIR_OPT = "--dir"  # the option naming the project folder (only its value is read here)
DONE_RESULT = "done"  # the result word of an end message when the run exits 0
BLOCKED_RESULT = "blocked"  # the result word of an end message for any other exit
UNCAUGHT_EXIT = 1  # the exit code of a run that raised an exception (the interpreter's own code)
NO_BLOCK_LINE = "no block file written since the start"  # the summary when no block file is newer than the start
EXIT_LINE = "exit code {code}"  # the first summary line of a blocked end: the exit code of the run

SenderFor = Callable[[str], Sender | None]  # the sender of the project folder, or None when nothing is sent
Clock = Callable[[], datetime]  # the current time, aware, in UTC
CostOf = Callable[[Path], float]  # the USD of the metrics below a folder (batch_cost)


class _NoticeArgsError(Exception):
    """The arguments of a run call that the notice cannot read; the call runs unchanged."""


class _Parser(argparse.ArgumentParser):
    """An argument parser that raises instead of exiting the process."""

    def error(self, message: str) -> NoReturn:
        raise _NoticeArgsError(message)


class _Marker(NamedTuple):
    """The ENV_RUN_NOTICE marker: the pid of the run, its start time and its start cost."""

    pid: int
    start: datetime
    cost: float


def utc_now() -> datetime:
    """-> the current time, aware, in UTC. The composition root passes this as the clock."""
    return datetime.now(UTC)


def _marker_text(pid: int, start: datetime, cost: float) -> str:
    """-> the marker value `pid start cost`: the pid, the ISO start time and the cost as repr."""
    return f"{pid} {start.isoformat()} {cost!r}"


def _marker_of(value: str | None) -> _Marker | None:
    """-> the marker that `value` holds, or None when it is missing or not a marker."""
    if not value:
        return None
    try:
        pid, start, cost = value.split(" ")
        return _Marker(int(pid), datetime.fromisoformat(start), float(cost))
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


def _call_of(args: list[str]) -> tuple[str, str] | None:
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


def _folder_of(work_dir: str, name: str) -> str:
    """-> the stage folder of a run name: the feature folder, or the phase folder of `F/phases/NN`."""
    return os.path.join(work_dir, WORK_DIR, name)


def _task_folders(work_dir: str, name: str) -> tuple[list[str], int]:
    """-> (the task folders of the run, the estimated tasks of the phases not yet planned). A phase name, a stage without phases and a feature with no Plan.md count their own folder; a feature counts its planned phase folders."""
    root = _folder_of(work_dir, name)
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


def _notify(send: Sender | None, build: Callable[[], str]) -> None:
    """Build the text and send it through SEND when there is a sender. A failure of either is logged by error class only: the notice never stops the run."""
    if send is None:
        return
    try:
        send(build())
    except Exception as err:  # noqa: BLE001 - the notice must not change the run; any error is logged by its class only
        logger.error("run notice failed: %s", type(err).__name__)


def _start_cost(work_dir: str, cost_of: CostOf) -> float:
    """-> the batch cost at the start of the run in WORK_DIR; 0.0 when it cannot be read (logged by error class only, the run goes on)."""
    try:
        return cost_of(Path(work_dir))
    except Exception as err:  # noqa: BLE001 - the notice must not change the run; any error is logged by its class only
        logger.error("run notice cost failed: %s", type(err).__name__)
        return 0.0


def _start_text(work_dir: str, name: str) -> str:
    """-> the start message of the run NAME in WORK_DIR: the project, the name and the task count."""
    titles, estimate = _task_folders_titles(work_dir, name)
    return start_message(os.path.basename(work_dir), name, len(titles) + estimate, BACKLOG_TELEGRAM_MAX_CHARS)


def _task_folders_titles(work_dir: str, name: str) -> tuple[list[str], int]:
    """-> (the task titles of the run, the estimated tasks of the unplanned phases)."""
    folders, estimate = _task_folders(work_dir, name)
    return _titles(folders), estimate


def _end_text(work_dir: str, name: str, start: datetime, start_cost: float, now: Clock, cost_of: CostOf, code: int) -> str:
    """-> the end message of the run NAME: done with the task titles when code is 0, else blocked with the exit code and the first line of the newest block file since the start."""
    seconds = (now() - start).total_seconds()
    cost = cost_of(Path(work_dir)) - start_cost
    if code == 0:
        folders, _ = _task_folders(work_dir, name)
        result, summary = DONE_RESULT, tuple(_titles(folders))
    else:
        result = BLOCKED_RESULT
        summary = (EXIT_LINE.format(code=code), _newest_block_line(_folder_of(work_dir, name), start))
    end = RunEnd(os.path.basename(work_dir), name, result, seconds, cost, summary)
    return run_end_message(end, BACKLOG_TELEGRAM_MAX_CHARS)


def driver_run(
    args: list[str],
    environ: MutableMapping[str, str],
    run: Callable[[], int],
    send: SenderFor,
    now: Clock,
    cost_of: CostOf = batch_cost,
) -> int:
    """-> the exit code of RUN, the whole entry script, with one start and one end message for a run ARGS names. The start sets the ENV_RUN_NOTICE marker in ENVIRON for the child processes; `send` gives the sender of the folder of the run (None: nothing is sent). A marker of another pid means a child: it runs without a notice. A batch (ENV_BACKLOG_BATCH) sends no end: the loop sends its own."""
    call = _call_of(args)
    marker = _marker_of(environ.get(ENV_RUN_NOTICE))
    if call is None or (marker is not None and marker.pid != os.getpid()):
        return run()
    name, work_dir = call
    sender = send(work_dir)
    if marker is None:
        start, start_cost = now(), _start_cost(work_dir, cost_of)
        environ[ENV_RUN_NOTICE] = _marker_text(os.getpid(), start, start_cost)
        _notify(sender, lambda: _start_text(work_dir, name))
    else:
        start, start_cost = marker.start, marker.cost
    code = UNCAUGHT_EXIT
    try:
        code = run()
        return code
    except SystemExit as err:
        code = _exit_code(err.code)
        raise
    finally:
        if not environ.get(ENV_BACKLOG_BATCH):
            _notify(sender, lambda: _end_text(work_dir, name, start, start_cost, now, cost_of, code))


def make_notice_sender(work_dir: str, secrets_path: Path, post: Post) -> Sender | None:
    """-> the sender of the project at WORK_DIR, from its backlog_loop sender setting. None when the Telegram secrets lack a key (nothing sent, nothing logged) or when the setting, the plan or the secrets file cannot be read (logged by error class only)."""
    try:
        setting = project_config(Path(work_dir)).get(BACKLOG_LOOP_KEY, BACKLOG_LOOP_DEFAULT)[BACKLOG_LOOP_SENDER_KEY]
        if setting == BACKLOG_SENDER_TELEGRAM and not all(read_secrets(secrets_path).get(key) for key in SECRET_KEYS):
            return None
        return make_sender(setting, secrets_path, post)
    except Exception as err:  # noqa: BLE001 - the notice must not change the run; any error is logged by its class only
        logger.error("run notice off: %s", type(err).__name__)
        return None
