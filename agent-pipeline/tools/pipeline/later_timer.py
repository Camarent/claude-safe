"""The systemd user timer of the later.md loop: install writes the service and timer units for the named projects and enables the timer; uninstall disables the timer and removes both units.

The units hold no token, chat id or permission flag: the loop reads its secrets from the secrets file at each wake."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from pipeline.configuration.later_loop import (
    LATER_CHECKOUT_MARK,
    LATER_LOOP_RUN_CMD,
    LATER_PATH_VAR,
    LATER_PROJECT_OPT,
    LATER_PYTHON,
    LATER_PYTHON_ISOLATED,
    LATER_SERVICE_TYPE,
    LATER_SYSTEMCTL,
    LATER_SYSTEMCTL_DISABLE,
    LATER_SYSTEMCTL_ENABLE,
    LATER_SYSTEMCTL_NOW,
    LATER_SYSTEMCTL_RELOAD,
    LATER_TIMER_CALENDAR,
    LATER_TIMER_PERSISTENT,
    LATER_TIMER_TARGET,
    LATER_UNIT_SERVICE,
    LATER_UNIT_TIMER,
)


class TimerError(Exception):
    """A timer command that cannot run or failed. The message is shown to the owner."""


@dataclass(frozen=True, slots=True)
class TimerPorts:
    """The seams of the timer commands: the units folder, whether systemctl exists, and systemctl itself."""

    units_dir: Path
    has_systemctl: bool
    # Runs systemctl with ARGS in the user scope -> (exit code, stderr text).
    systemctl: Callable[[Sequence[str]], tuple[int, str]]


def unit_word(text: str) -> str:
    """Quote TEXT as one systemd unit word. Backslash and double quote are escaped; percent and dollar are doubled so systemd does not expand them."""
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$")
    return f'"{escaped}"'


def render_service(script: Path, projects: Sequence[Path], path_env: str) -> str:
    """The service unit text: one oneshot wake of the loop tool for PROJECTS, with the caller's PATH."""
    argv = [LATER_PYTHON, LATER_PYTHON_ISOLATED, str(script), LATER_LOOP_RUN_CMD]
    for project in projects:
        argv += [LATER_PROJECT_OPT, str(project)]
    exec_start = " ".join(unit_word(word) for word in argv)
    path_assignment = unit_word(f"{LATER_PATH_VAR}={path_env}")
    return f"[Unit]\nDescription=one wake of the later.md loop\n\n[Service]\nType={LATER_SERVICE_TYPE}\nEnvironment={path_assignment}\nExecStart={exec_start}\n"


def render_timer() -> str:
    """The timer unit text: an hourly persistent timer that starts the service."""
    return (
        "[Unit]\nDescription=hourly wake of the later.md loop\n\n"
        f"[Timer]\nOnCalendar={LATER_TIMER_CALENDAR}\nPersistent={LATER_TIMER_PERSISTENT}\n\n"
        f"[Install]\nWantedBy={LATER_TIMER_TARGET}\n"
    )


def _run(ports: TimerPorts, args: Sequence[str]) -> None:
    """Run systemctl with ARGS through PORTS. Raises TimerError on a non-zero exit."""
    code, err = ports.systemctl(args)
    if code != 0:
        raise TimerError(f"{LATER_SYSTEMCTL} {' '.join(args)} failed with exit {code}: {err.strip()}")


def _require_systemctl(ports: TimerPorts) -> None:
    """Raise TimerError when systemctl is not on PATH: the timer needs systemd."""
    if not ports.has_systemctl:
        raise TimerError(f"{LATER_SYSTEMCTL} is not on PATH: the user timer needs systemd")


def install(ports: TimerPorts, script: Path, projects: Sequence[Path], path_env: str) -> None:
    """Write the service and timer units for PROJECTS, then reload and enable the timer.

    Raises TimerError before any file is written when systemctl is missing or a project is no git checkout."""
    _require_systemctl(ports)
    for project in projects:
        if not (project / LATER_CHECKOUT_MARK).exists():
            raise TimerError(f"{project} is no git checkout: the loop needs a git project folder")
    ports.units_dir.mkdir(parents=True, exist_ok=True)
    (ports.units_dir / LATER_UNIT_SERVICE).write_text(render_service(script, projects, path_env), encoding="utf-8")
    (ports.units_dir / LATER_UNIT_TIMER).write_text(render_timer(), encoding="utf-8")
    _run(ports, [LATER_SYSTEMCTL_RELOAD])
    _run(ports, [LATER_SYSTEMCTL_ENABLE, LATER_SYSTEMCTL_NOW, LATER_UNIT_TIMER])


def uninstall(ports: TimerPorts) -> bool:
    """Disable the timer, remove both unit files and reload. -> False when no unit was there.

    Disabling the timer stops only the timer: a running service is left to finish."""
    service = ports.units_dir / LATER_UNIT_SERVICE
    timer = ports.units_dir / LATER_UNIT_TIMER
    if not service.exists() and not timer.exists():
        return False
    _require_systemctl(ports)
    if timer.exists():
        _run(ports, [LATER_SYSTEMCTL_DISABLE, LATER_SYSTEMCTL_NOW, LATER_UNIT_TIMER])
    service.unlink(missing_ok=True)
    timer.unlink(missing_ok=True)
    _run(ports, [LATER_SYSTEMCTL_RELOAD])
    return True
