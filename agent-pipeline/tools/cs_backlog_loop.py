#!/usr/bin/env python3
"""cs-backlog-loop: one wake of the unattended backlog.md loop for each project named with --project.

    cs-backlog-loop run --project PATH [--project PATH ...]    one wake per project, in the order given
    cs-backlog-loop install --project PATH [...]               write the user timer units for the projects and enable the timer
    cs-backlog-loop uninstall                                  disable the timer and remove its units
    cs-backlog-loop prune --project PATH [...]                 list the batch folders the prune would delete; deletes nothing

Each project gets its own wake; a failure in one is logged and the next still runs, and the exit code is then 1. The real command, session, sender and clock are built only in the __main__ block, through real_ports; main without a port builder refuses to run."""

import argparse
import getpass
import logging
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir
from pipeline import backlog_timer, claude, driver_reexec, scratch
from pipeline import session as session_mod
from pipeline.backlog_checks import wave_held
from pipeline.backlog_file import BacklogError, backlog_store
from pipeline.backlog_gh import gh_login_refusal
from pipeline.backlog_git import BacklogGit
from pipeline.backlog_merged import stage_merged
from pipeline.backlog_ports import LoopPorts
from pipeline.backlog_prune import PrunedFolder, default_probes, folder_days_of, prune_batch_folders
from pipeline.backlog_send import http_post, make_sender, read_secrets
from pipeline.backlog_state import LoopState
from pipeline.backlog_timer import TimerError, TimerPorts
from pipeline.backlog_wake import WakeSettings, wake
from pipeline.briefs_text import scratch_note
from pipeline.configuration import LAUNCHER_KEY, ORCH_LOG, WORK_DIR, tool_cmd
from pipeline.configuration.backlog import BACKLOG_WRAPPER, ENV_BACKLOG_BATCH
from pipeline.configuration.backlog_chain import BACKLOG_LOOP_SELF_FILED_LIMIT, BACKLOG_LOOP_SELF_FILED_LIMIT_KEY
from pipeline.configuration.backlog_loop import (
    BACKLOG_GH_TOKEN_KEY,
    BACKLOG_LINGER_NO,
    BACKLOG_LINGER_PROPERTY,
    BACKLOG_LINGER_YES,
    BACKLOG_LOGINCTL,
    BACKLOG_LOGINCTL_SHOW,
    BACKLOG_LOGINCTL_VALUE,
    BACKLOG_LOOP_AGENT,
    BACKLOG_LOOP_BLOCK_FILES,
    BACKLOG_LOOP_CAP,
    BACKLOG_LOOP_CAP_KEY,
    BACKLOG_LOOP_DEFAULT,
    BACKLOG_LOOP_KEY,
    BACKLOG_LOOP_REPLANS_KEY,
    BACKLOG_LOOP_RESUME_KEY,
    BACKLOG_LOOP_RETRY_KEY,
    BACKLOG_LOOP_RUN_CMD,
    BACKLOG_LOOP_SENDER_KEY,
    BACKLOG_LOOP_STUCK_HOURS,
    BACKLOG_LOOP_STUCK_HOURS_KEY,
    BACKLOG_LOOP_WATCH_KEY,
    BACKLOG_PATH_VAR,
    BACKLOG_PROJECT_OPT,
    BACKLOG_RETRO_DIR,
    BACKLOG_RETRO_NUMBERS_FILE,
    BACKLOG_RETRO_NUMBERS_SCRIPT,
    BACKLOG_SECRETS_PATH,
    BACKLOG_SYSTEMCTL,
    BACKLOG_SYSTEMCTL_USER,
    BACKLOG_TEMP_ROOTS,
    BACKLOG_TMPDIR_VAR,
    BACKLOG_UNITS_DIR,
)
from pipeline.configuration.project import project as project_config
from pipeline.stuck_reminder import StuckPorts, remind

logger = logging.getLogger(__name__)

NO_PROJECT_EXIT = 2  # exit code when no --project is named
REFUSED_EXIT = 1  # exit code when no port builder is given: nothing ran
FAILED_EXIT = 1  # exit code when one project's wake raised
TIMER_INSTALL_CMD = "install"  # subcommand that writes the user timer units and enables the timer
TIMER_UNINSTALL_CMD = "uninstall"  # subcommand that disables the timer and removes its units
PRUNE_CMD = "prune"  # subcommand that lists the batch folders the prune would delete; deletes nothing


def real_ports(repo: Path) -> tuple[LoopPorts, WakeSettings]:
    """The real ports and settings of the project at REPO. Called only from the __main__ block."""
    cfg = project_config(repo)
    loop_cfg = cfg.get(BACKLOG_LOOP_KEY, BACKLOG_LOOP_DEFAULT)
    cap = loop_cfg.get(BACKLOG_LOOP_CAP_KEY, BACKLOG_LOOP_CAP)
    if cap < 1:  # refused here, once per wake, with the setting named: the picker would raise without it
        raise BacklogError(f"{BACKLOG_LOOP_KEY}.{BACKLOG_LOOP_CAP_KEY} must be at least 1, got {cap}: set it in pipeline.json")
    folder_days = folder_days_of(loop_cfg)  # refused here too, once per wake: a bad setting names itself
    watched = tuple(Path(folder) for folder in loop_cfg[BACKLOG_LOOP_WATCH_KEY]) if BACKLOG_LOOP_WATCH_KEY in loop_cfg else (repo,)
    secrets_path = Path.home() / BACKLOG_SECRETS_PATH
    gh_env = {
        k: v for k, v in read_secrets(secrets_path, (BACKLOG_GH_TOKEN_KEY,)).items() if v
    }  # the batch's GH_TOKEN: {} when the file, the key or its value is missing
    ports = LoopPorts(
        command=lambda args, cwd, env, log_path: _command_exit(args, cwd, _with_env(gh_env, env), log_path),
        session=lambda prompt, cwd, env: _session_usage(prompt, cwd, {**gh_env, **env}),
        send=make_sender(loop_cfg[BACKLOG_LOOP_SENDER_KEY], secrets_path, http_post),
        now=lambda: datetime.now(UTC),
    )
    settings = WakeSettings(
        git=BacklogGit(repo),
        launcher=cfg.get(LAUNCHER_KEY),
        replans=loop_cfg[BACKLOG_LOOP_REPLANS_KEY],
        retries=loop_cfg[BACKLOG_LOOP_RETRY_KEY],
        resume_max=loop_cfg[BACKLOG_LOOP_RESUME_KEY],
        block_files=lambda batch: _block_files(repo, batch),
        retro_command=lambda batch: _retro_command(repo, batch),
        pause_command=f"{BACKLOG_WRAPPER} pause",
        batch_cap=cap,
        gh_refusal=lambda: gh_login_refusal(str(repo), gh_env),
        watched=watched,
        stuck_hours=loop_cfg.get(BACKLOG_LOOP_STUCK_HOURS_KEY, BACKLOG_LOOP_STUCK_HOURS),
        driver_live=wave_held,
        self_filed_limit=loop_cfg.get(BACKLOG_LOOP_SELF_FILED_LIMIT_KEY, BACKLOG_LOOP_SELF_FILED_LIMIT),
        merged=lambda folder, stage: stage_merged(folder, stage, gh_env),
        prune=lambda folder_repo, dry_run: _prune_folders(folder_repo, folder_days, dry_run, watched),
        store=lambda folder: backlog_store(folder, {}),  # the loop owns no batch: origin is the project
    )
    return ports, settings


def _prune_folders(repo: Path, folder_days: int, dry_run: bool, watched: Sequence[Path] = ()) -> list[PrunedFolder]:
    """-> the batch folders of REPO and of the WATCHED projects the prune takes: deleted, or listed on a dry run. A wake calls it with dry_run
    False while it holds the loop lock of REPO itself, so that lock reads as free; every other lock, and each lock of a listing, is really probed.
    FOLDER_DAYS is REPO's limit; a watched project keeps its own folder_days setting."""
    probes = default_probes()
    real_held = probes.loop_lock_held
    if not dry_run:
        probes = replace(probes, loop_lock_held=lambda folder: folder != repo and real_held(folder))
    pruned = prune_batch_folders([repo], probes, folder_days, dry_run=dry_run)
    for folder in dict.fromkeys(path.resolve() for path in watched):
        if folder == repo.resolve():
            continue
        try:
            days = folder_days_of(project_config(folder).get(BACKLOG_LOOP_KEY, BACKLOG_LOOP_DEFAULT))
            pruned += prune_batch_folders([folder], probes, days, dry_run=dry_run)
        except Exception:  # one watched project's failure must not stop the wake of this one; the traceback is logged here
            logger.exception("batch folder prune of the watched project %s failed", folder)
    return pruned


def _list_prunes(projects: Sequence[str], build: Callable[[Path], tuple[LoopPorts, WakeSettings]] | None) -> int:
    """Print the batch folders the prune of each project would delete; nothing is deleted.
    -> 0, 1 when a project's settings could not be built, 2 when no project is named."""
    if not projects:
        print(f"name the project to list with {BACKLOG_PROJECT_OPT} PATH (repeat it for each project)", file=sys.stderr)
        return NO_PROJECT_EXIT
    if build is None:
        print("cs-backlog-loop has no ports to run with: refused", file=sys.stderr)
        return REFUSED_EXIT
    code = 0
    for name in projects:
        repo = Path(name).resolve()
        try:
            _, settings = build(repo)
        except Exception:  # one project's failure must not stop the others; the traceback is logged here
            logger.exception("prune listing of %s failed", repo)
            code = FAILED_EXIT
            continue
        for rec in settings.prune(repo, True) if settings.prune is not None else ():
            print(f"would delete {rec.project / WORK_DIR / rec.name}, age {rec.age_days:.1f} days")
    return code


def _with_env(extra: Mapping[str, str], env: Mapping[str, str] | None) -> Mapping[str, str] | None:
    """-> ENV with EXTRA added under it (ENV wins on a shared key); None stays None when EXTRA is empty."""
    if not extra:
        return env
    return {**extra, **(env or {})}


def real_timer_ports() -> TimerPorts:
    """The real units folder, systemctl check and systemctl of the user timer. Called only from the __main__ block."""
    return TimerPorts(
        units_dir=Path.home() / BACKLOG_UNITS_DIR,
        has_systemctl=shutil.which(BACKLOG_SYSTEMCTL) is not None,
        systemctl=_systemctl,
        linger=_linger,
    )


def _systemctl(args: Sequence[str]) -> tuple[int, str]:
    """Run systemctl --user with ARGS -> (exit code, stderr text)."""
    done = subprocess.run([BACKLOG_SYSTEMCTL, BACKLOG_SYSTEMCTL_USER, *args], check=False, capture_output=True, text=True)
    return done.returncode, done.stderr


def _linger() -> bool | None:
    """Whether linger is on for the current user -> True or False, or None when loginctl is missing, the user is unknown or the query fails."""
    if shutil.which(BACKLOG_LOGINCTL) is None:
        return None
    try:
        user = getpass.getuser()
        done = subprocess.run(
            [BACKLOG_LOGINCTL, BACKLOG_LOGINCTL_SHOW, user, f"--property={BACKLOG_LINGER_PROPERTY}", BACKLOG_LOGINCTL_VALUE],
            check=False,
            capture_output=True,
            text=True,
        )
    except (KeyError, OSError):
        return None
    if done.returncode != 0:
        return None
    return {BACKLOG_LINGER_YES: True, BACKLOG_LINGER_NO: False}.get(done.stdout.strip())


def _block_files(repo: Path, batch: str) -> tuple[str, ...]:
    """The block files present in the folder of BATCH under REPO: the names a retry prompt cites."""
    folder = repo / WORK_DIR / batch
    return tuple(name for name in BACKLOG_LOOP_BLOCK_FILES if (folder / name).is_file())


def _retro_command(repo: Path, batch: str) -> list[str]:
    """The shared retro tool, writing the numbers file of BATCH under REPO from the batch's orch log."""
    folder = repo / WORK_DIR / batch
    numbers = folder / BACKLOG_RETRO_DIR / BACKLOG_RETRO_NUMBERS_FILE
    return [*shlex.split(tool_cmd(BACKLOG_RETRO_NUMBERS_SCRIPT)), "--verdict", "--orch", str(folder / ORCH_LOG), "--out", str(numbers)]


def _command_exit(args: Sequence[str], cwd: Path, env: Mapping[str, str] | None, log_path: Path) -> int:
    """Run ARGS in CWD with ENV added to the environment; its output is appended to LOG_PATH. -> the exit code."""
    run_env = None if env is None else {**os.environ, **env}
    with log_path.open("a", encoding="utf-8") as log:
        return subprocess.run(list(args), cwd=cwd, env=run_env, stdout=log, stderr=subprocess.STDOUT, check=False).returncode


def _session_usage(prompt: str, cwd: Path, env: Mapping[str, str]) -> dict[str, float]:
    """Run one headless session of the loop agent with PROMPT in CWD, with ENV added to its environment. It may run its own scripts
    from the scratch folder of the batch that ENV names. -> its usage."""
    batch = env.get(ENV_BACKLOG_BATCH, "")
    own = scratch.made_scratch(str(cwd / WORK_DIR / batch), str(cwd)) if batch else ""
    args = claude.claude_args(BACKLOG_LOOP_AGENT, None, None, prompt + scratch_note(own), cwd, scratch=own)
    return session_mod.session(args, cwd, None, env_extra=dict(env))


def _install(names: Sequence[str], timer: TimerPorts | None) -> int:
    """Write the timer units for the projects NAMES and enable the timer. -> 0, or 1 when a timer command refuses or fails."""
    if not names:
        print(f"name the project the timer wakes with {BACKLOG_PROJECT_OPT} PATH (repeat it for each project)", file=sys.stderr)
        return NO_PROJECT_EXIT
    if timer is None:
        print("cs-backlog-loop has no timer ports to install with: refused", file=sys.stderr)
        return REFUSED_EXIT
    temp_roots = (*BACKLOG_TEMP_ROOTS, os.environ.get(BACKLOG_TMPDIR_VAR, ""))
    try:
        backlog_timer.install(timer, Path(__file__).resolve(), [Path(name).resolve() for name in names], os.environ.get(BACKLOG_PATH_VAR, ""), temp_roots)
    except TimerError as err:
        print(f"cs-backlog-loop install: {err}", file=sys.stderr)
        return FAILED_EXIT
    notice = backlog_timer.linger_notice(timer.linger())
    if notice:
        print(notice)
    return 0


def _uninstall(timer: TimerPorts | None) -> int:
    """Disable the timer and remove its units. -> 0 (also when none was installed), or 1 when a timer command refuses or fails."""
    if timer is None:
        print("cs-backlog-loop has no timer ports to uninstall with: refused", file=sys.stderr)
        return REFUSED_EXIT
    try:
        removed = backlog_timer.uninstall(timer)
    except TimerError as err:
        print(f"cs-backlog-loop uninstall: {err}", file=sys.stderr)
        return FAILED_EXIT
    print("timer removed" if removed else "no timer installed: nothing to remove")
    return 0


def _remind_stuck(repo: Path, ports: LoopPorts, settings: WakeSettings) -> None:
    """Run the stuck reminder over the watched folders of the loop at REPO. A failure is logged here and never stops the wake."""
    stuck_ports = StuckPorts(now=ports.now, send=ports.send, driver_live=settings.driver_live, merged=settings.merged)
    try:
        remind(LoopState(repo), settings.watched, stuck_ports, settings.stuck_hours)
    except Exception:
        logger.exception("stuck reminder of the loop at %s failed", repo)


def _run_argv(script: str, names: Sequence[str]) -> list[str]:
    """-> the argv of a `run` of the projects NAMES, under the tool SCRIPT: what a re-exec starts again."""
    return [script, BACKLOG_LOOP_RUN_CMD, *(part for name in names for part in (BACKLOG_PROJECT_OPT, name))]


def _parser() -> argparse.ArgumentParser:
    """The argument parser of the loop entry script: the run, timer install and uninstall, and prune subcommands."""
    parser = argparse.ArgumentParser(prog="cs-backlog-loop")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser(BACKLOG_LOOP_RUN_CMD, help="one wake per project")
    run.add_argument(BACKLOG_PROJECT_OPT, action="append", default=[], dest="projects", metavar="PATH")
    install_cmd = commands.add_parser(TIMER_INSTALL_CMD, help="write the user timer units and enable the timer")
    install_cmd.add_argument(BACKLOG_PROJECT_OPT, action="append", default=[], dest="projects", metavar="PATH")
    commands.add_parser(TIMER_UNINSTALL_CMD, help="disable the timer and remove its units")
    prune_cmd = commands.add_parser(PRUNE_CMD, help="list the batch folders the prune would delete; deletes nothing")
    prune_cmd.add_argument(BACKLOG_PROJECT_OPT, action="append", default=[], dest="projects", metavar="PATH")
    return parser


def _timer_or_prune(args: argparse.Namespace, build: Callable[[Path], tuple[LoopPorts, WakeSettings]] | None, timer: TimerPorts | None) -> int:
    """Run the timer install or uninstall, or the prune listing, as ARGS names it (any other command is the prune). -> its exit code."""
    if args.command == TIMER_INSTALL_CMD:
        return _install(args.projects, timer)
    if args.command == TIMER_UNINSTALL_CMD:
        return _uninstall(timer)
    return _list_prunes(args.projects, build)


@dataclass(frozen=True, slots=True)
class _ChainContext:
    """What every project chain of one `run` shares: the projects in order, the tools fingerprint at start, the fingerprint reader and REEXEC."""

    projects: Sequence[str]
    started: str
    fingerprint: Callable[[], str]
    reexec: Callable[..., None] | None


def _chain(
    repo: Path,
    ports: LoopPorts,
    settings: WakeSettings,
    index: int,
    ctx: _ChainContext,
) -> tuple[bool, bool]:
    """Run the chain of project INDEX of the projects of CTX at REPO: one wake after another, each taking the loop lock and giving it back,
    until a wake does not sync or the tools change. -> (failed, reexeced): failed when a wake raised; reexeced when REEXEC ran with the pending
    projects, so the run must end."""
    failed = False
    while True:
        try:
            synced = wake(repo, ports, settings)
        except Exception:  # the traceback is logged here, the batch state stays saved
            logger.exception("loop wake of %s failed", repo)
            failed = True
            synced = False
        changed = ctx.fingerprint() != ctx.started  # the tools changed: no new batch runs in this process
        pending = ctx.projects[index if synced else index + 1 :]  # an unsynced wake ends the chain of this project
        if changed and ctx.reexec is not None and pending:
            _remind_stuck(repo, ports, settings)
            ctx.reexec(argv=_run_argv(sys.argv[0], pending))
            return failed, True
        if changed or not synced:
            return failed, False


def _run_projects(
    projects: Sequence[str],
    build: Callable[[Path], tuple[LoopPorts, WakeSettings]] | None,
    fingerprint: Callable[[], str],
    reexec: Callable[..., None] | None,
) -> int:
    """Run the wake chain of each of PROJECTS in order. -> 0 when done, 1 when a wake or a project's ports raised, 2 when no project is named,
    1 when no BUILD is given (nothing runs)."""
    if not projects:
        print(f"name the project to wake with {BACKLOG_PROJECT_OPT} PATH (repeat it for each project)", file=sys.stderr)
        return NO_PROJECT_EXIT
    if build is None:
        print("cs-backlog-loop has no ports to run with: refused", file=sys.stderr)
        return REFUSED_EXIT
    code = 0
    ctx = _ChainContext(projects=projects, started=fingerprint(), fingerprint=fingerprint, reexec=reexec)
    for index, name in enumerate(projects):
        repo = Path(name).resolve()
        try:
            ports, settings = build(repo)
        except Exception:  # one project's failure must not stop the others; the traceback is logged here
            logger.exception("loop wake of %s failed", repo)
            code = FAILED_EXIT
            continue
        failed, reexeced = _chain(repo, ports, settings, index, ctx)
        if failed:
            code = FAILED_EXIT
        if reexeced:
            return code
        _remind_stuck(repo, ports, settings)  # once per project chain, also while the loop is paused: the wake returns early then
    return code


def main(
    argv: Sequence[str],
    build: Callable[[Path], tuple[LoopPorts, WakeSettings]] | None = None,
    timer: TimerPorts | None = None,
    fingerprint: Callable[[], str] = driver_reexec.tools_fingerprint,
    reexec: Callable[..., None] | None = None,
) -> int:
    """Run the wake of each --project in order, or install or uninstall the user timer. -> 0 when done, 1 when a wake raised or a timer
    command failed or had no ports, 2 when no project is named. BUILD gives the ports and settings of a project; TIMER gives the timer ports.
    Without a port argument nothing runs and the exit code is 1.
    A project's chain runs one wake after another while each wake ends a batch synced with no failure reason; the loop lock is given back between them.
    When the FINGERPRINT of the tools changes during a wake, no further batch starts in this process: REEXEC runs with `run` and the current
    and remaining projects, without the current one when its wake did not sync (with no REEXEC the chain of that project stops, and the
    projects after it still get their own first wake in this process; production always passes REEXEC)."""
    args = _parser().parse_args(argv)
    if args.command == BACKLOG_LOOP_RUN_CMD:
        return _run_projects(args.projects, build, fingerprint, reexec)
    return _timer_or_prune(args, build, timer)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], real_ports, real_timer_ports(), reexec=driver_reexec.reexec_process))
