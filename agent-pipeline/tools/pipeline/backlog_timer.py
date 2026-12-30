"""The systemd user timer of the backlog.md loop: install writes the service and timer units for the named projects and enables the timer; uninstall disables the timer and removes both units.

The units hold no token, chat id or permission flag: the loop reads its secrets from the secrets file at each wake."""

import shlex
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path, PurePosixPath

from pipeline.configuration.backlog_loop import (
    BACKLOG_CHECKOUT_MARK,
    BACKLOG_LINGER_OFF_NOTICE,
    BACKLOG_LINGER_UNKNOWN_NOTICE,
    BACKLOG_LOOP_RUN_CMD,
    BACKLOG_PATH_VAR,
    BACKLOG_PROJECT_OPT,
    BACKLOG_PYTHON,
    BACKLOG_PYTHON_ISOLATED,
    BACKLOG_SERVICE_TYPE,
    BACKLOG_SYSTEMCTL,
    BACKLOG_SYSTEMCTL_DISABLE,
    BACKLOG_SYSTEMCTL_ENABLE,
    BACKLOG_SYSTEMCTL_NOW,
    BACKLOG_SYSTEMCTL_RELOAD,
    BACKLOG_TIMER_CALENDAR,
    BACKLOG_TIMER_PERSISTENT,
    BACKLOG_TIMER_TARGET,
    BACKLOG_UNIT_SERVICE,
    BACKLOG_UNIT_TIMER,
)

SERVICE_COMMAND = "ExecStart="  # starts the command line of a service unit


class TimerError(Exception):
    """A timer command that cannot run or failed. The message is shown to the owner."""


@dataclass(frozen=True, slots=True)
class TimerPorts:
    """The seams of the timer commands: the units folder, whether systemctl exists, and systemctl itself."""

    units_dir: Path
    has_systemctl: bool
    # Runs systemctl with ARGS in the user scope -> (exit code, stderr text).
    systemctl: Callable[[Sequence[str]], tuple[int, str]]
    # Whether linger is on for the user -> True, False, or None when it cannot be read.
    linger: Callable[[], bool | None]


def unit_path(path_env: str, temp_roots: Sequence[str]) -> str:
    """The PATH the service runs with: the folders of PATH_ENV, each once and in order, without relative or
    missing folders and without folders at or under a TEMP_ROOTS folder."""
    roots = [PurePosixPath(root) for root in temp_roots if root]
    kept: list[str] = []
    seen: set[PurePosixPath] = set()
    for entry in path_env.split(":"):
        folder = PurePosixPath(entry)
        if not entry or not folder.is_absolute() or folder in seen:
            continue
        if any(folder == root or folder.is_relative_to(root) for root in roots):
            continue
        if not Path(entry).is_dir():
            continue
        seen.add(folder)
        kept.append(entry)
    return ":".join(kept)


def linger_notice(linger: bool | None) -> str:
    """The note install prints about linger: "" when linger is on, the note for off, or the note that it could not be checked when LINGER is None."""
    if linger is None:
        return BACKLOG_LINGER_UNKNOWN_NOTICE
    return "" if linger else BACKLOG_LINGER_OFF_NOTICE


def unit_word(text: str) -> str:
    """Quote TEXT as one systemd unit word. Backslash and double quote are escaped; percent and dollar are doubled so systemd does not expand them."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
    return f'"{escaped}"'


def render_service(script: Path, projects: Sequence[Path], path_env: str) -> str:
    """The service unit text: one oneshot wake of the loop tool for PROJECTS, with the caller's PATH."""
    argv = [BACKLOG_PYTHON, BACKLOG_PYTHON_ISOLATED, str(script), BACKLOG_LOOP_RUN_CMD]
    for project in projects:
        argv += [BACKLOG_PROJECT_OPT, str(project)]
    exec_start = " ".join(unit_word(word) for word in argv)
    path_assignment = unit_word(f"{BACKLOG_PATH_VAR}={path_env}")
    return f"[Unit]\nDescription=one wake of the backlog.md loop\n\n[Service]\nType={BACKLOG_SERVICE_TYPE}\nEnvironment={path_assignment}\n{SERVICE_COMMAND}{exec_start}\n"


def service_projects(units_dir: Path) -> list[Path]:
    """-> the projects the installed timer wakes, read back from the service unit render_service wrote; [] when the timer is not installed."""
    service = units_dir / BACKLOG_UNIT_SERVICE
    if not service.is_file() or not (units_dir / BACKLOG_UNIT_TIMER).is_file():
        return []
    commands = [line.removeprefix(SERVICE_COMMAND) for line in service.read_text(encoding="utf-8").splitlines() if line.startswith(SERVICE_COMMAND)]
    words = [word.replace("%%", "%").replace("$$", "$") for command in commands for word in shlex.split(command)]
    return [Path(value) for option, value in pairwise(words) if option == BACKLOG_PROJECT_OPT]


def render_timer() -> str:
    """The timer unit text: an hourly persistent timer that starts the service."""
    return (
        "[Unit]\nDescription=hourly wake of the backlog.md loop\n\n"
        f"[Timer]\nOnCalendar={BACKLOG_TIMER_CALENDAR}\nPersistent={BACKLOG_TIMER_PERSISTENT}\n\n"
        f"[Install]\nWantedBy={BACKLOG_TIMER_TARGET}\n"
    )


def _run(ports: TimerPorts, args: Sequence[str]) -> None:
    """Run systemctl with ARGS through PORTS. Raises TimerError on a non-zero exit."""
    code, err = ports.systemctl(args)
    if code != 0:
        raise TimerError(f"{BACKLOG_SYSTEMCTL} {' '.join(args)} failed with exit {code}: {err.strip()}")


def _require_systemctl(ports: TimerPorts) -> None:
    """Raise TimerError when systemctl is not on PATH: the timer needs systemd."""
    if not ports.has_systemctl:
        raise TimerError(f"{BACKLOG_SYSTEMCTL} is not on PATH: the user timer needs systemd")


def install(ports: TimerPorts, script: Path, projects: Sequence[Path], path_env: str, temp_roots: Sequence[str]) -> None:
    """Write the service and timer units for PROJECTS, then reload and enable the timer. The service PATH is
    the usable part of PATH_ENV (see unit_path) with TEMP_ROOTS left out.

    Raises TimerError before any file is written when systemctl is missing or a project is no git checkout."""
    _require_systemctl(ports)
    for project in projects:
        if not (project / BACKLOG_CHECKOUT_MARK).exists():
            raise TimerError(f"{project} is no git checkout: the loop needs a git project folder")
    ports.units_dir.mkdir(parents=True, exist_ok=True)
    service_text = render_service(script, projects, unit_path(path_env, temp_roots))
    (ports.units_dir / BACKLOG_UNIT_SERVICE).write_text(service_text, encoding="utf-8")
    (ports.units_dir / BACKLOG_UNIT_TIMER).write_text(render_timer(), encoding="utf-8")
    _run(ports, [BACKLOG_SYSTEMCTL_RELOAD])
    _run(ports, [BACKLOG_SYSTEMCTL_ENABLE, BACKLOG_SYSTEMCTL_NOW, BACKLOG_UNIT_TIMER])


def uninstall(ports: TimerPorts) -> bool:
    """Disable the timer, remove both unit files and reload. -> False when no unit was there.

    Disabling the timer stops only the timer: a running service is left to finish."""
    service = ports.units_dir / BACKLOG_UNIT_SERVICE
    timer = ports.units_dir / BACKLOG_UNIT_TIMER
    if not service.exists() and not timer.exists():
        return False
    _require_systemctl(ports)
    if timer.exists():
        _run(ports, [BACKLOG_SYSTEMCTL_DISABLE, BACKLOG_SYSTEMCTL_NOW, BACKLOG_UNIT_TIMER])
    service.unlink(missing_ok=True)
    timer.unlink(missing_ok=True)
    _run(ports, [BACKLOG_SYSTEMCTL_RELOAD])
    return True
