"""The fixer launch of a run: the composition root (wave.py) calls launch before cli_wave.main.

For a run or feature with a stage name, launch runs the driver as a child process (the running interpreter in isolated mode, -I, the same script, the same arguments with an absolute --dir, the ENV_FIXER_CHILD marker) under fixer_hook.supervise, and forwards SIGTERM, SIGINT and SIGHUP to the child. The stage folder, the fixer session cwd and the report paths come from the --dir argument, made absolute before the child starts. Every other call returns None, and main runs in process as before.
"""

import os
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from pipeline import fixer_hook, fixer_retry, run_notice, supervise_ports
from pipeline.backlog_send import Sender, http_post
from pipeline.configuration import BACKLOG_SECRETS_PATH, ENV_FIXER_CHILD, FIXER_CHILD_ON, NO_FIXER_FLAG, WAVE_MODES
from pipeline.util import default_dir

DIR_OPT = "--dir"  # wave option naming the workspace dir (the stage folder and the fixer cwd)
DRY_RUN_FLAG = "--dry-run"  # a preview run starts no child
FORWARDED_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)  # sent to the child by the parent
SIGNAL_EXIT_BASE = 128  # exit code of a parent stopped by a signal with no child running: 128 + signal number


def dir_of(args) -> str:
    """-> the value of the --dir option of ARGS (`--dir D` or `--dir=D`), else default_dir()."""
    for i, arg in enumerate(args):
        if arg == DIR_OPT and i + 1 < len(args):
            return args[i + 1]
        if arg.startswith(DIR_OPT + "="):
            return arg[len(DIR_OPT) + 1 :]
    return default_dir()


def with_dir(args, work_dir) -> list:
    """-> a copy of ARGS whose --dir value (`--dir D` or `--dir=D`) is WORK_DIR; ARGS unchanged when it has no --dir."""
    out = list(args)
    for i, arg in enumerate(out):
        if arg == DIR_OPT and i + 1 < len(out):
            out[i + 1] = work_dir
            return out
        if arg.startswith(DIR_OPT + "="):
            out[i] = f"{DIR_OPT}={work_dir}"
            return out
    return out


def _notice_sender(work_dir: str) -> Sender | None:
    """-> the sender of the decision messages of the project at WORK_DIR (its backlog_loop sender setting); None when nothing is sent."""
    return run_notice.make_notice_sender(work_dir, Path.home() / BACKLOG_SECRETS_PATH, http_post)


def launch(
    args,
    script,
    environ,
    spawn=None,
    make_fixer=fixer_hook.run_fixer_in,
    make_retry=fixer_retry.retry_step_in,
    notify: Callable[[], None] = supervise_ports.no_notify,
    make_notify=_notice_sender,
):
    """-> the exit code of the supervised run of ARGS (the wave arguments), or None when the run goes in process.

    None when environ has the ENV_FIXER_CHILD marker, the args are not a run or feature call, no stage name is given, the call is a dry run, the --no-fixer option is set, or the fixer setting of the --dir folder is off.
    SCRIPT is the file the parent runs (made absolute here, the child runs in the --dir folder, and the child --dir is that absolute folder, so a relative --dir resolves once); SPAWN starts the child (Popen-like: wait, send_signal; None -> subprocess.Popen, looked up at call time), MAKE_FIXER(work_dir) -> the fixer runner and MAKE_RETRY(work_dir) -> the retry writer of the fixed asks. NOTIFY() is the blocked-message port passed to supervise. All are injected.
    """
    if environ.get(ENV_FIXER_CHILD) or DRY_RUN_FLAG in args or not args or args[0] not in WAVE_MODES:
        return None
    name = fixer_hook.stage_of(args)
    if name is None:
        return None
    work_dir = os.path.abspath(dir_of(args))
    settings = fixer_hook.fixer_settings(work_dir, NO_FIXER_FLAG not in args)
    if not settings.enabled:
        return None
    settings = settings._replace(retry_step=make_retry(work_dir), notify=make_notify(work_dir))
    stage = os.path.join(work_dir, fixer_hook.stage_dir_of(name))
    cmd = [sys.executable, "-I", os.path.abspath(script), *with_dir(args, work_dir)]
    child_env = {**environ, ENV_FIXER_CHILD: FIXER_CHILD_ON}
    start = spawn if spawn is not None else subprocess.Popen
    running: list = []  # the child now running (empty between runs): the target of the forwarded signals
    forwarded: list[int] = []  # the signals sent to a child: a stop the user asked for, never a crash to restart

    def run_driver() -> int:
        proc = start(cmd, cwd=work_dir, env=child_env)
        running.append(proc)
        try:
            return proc.wait()
        finally:
            running.clear()

    def forward(signum, frame) -> None:
        if not running:
            raise SystemExit(SIGNAL_EXIT_BASE + signum)
        forwarded.append(signum)
        running[-1].send_signal(signum)

    previous = {sig: signal.signal(sig, forward) for sig in FORWARDED_SIGNALS}
    try:
        return fixer_hook.supervise(
            stage,
            work_dir,
            run_driver,
            make_fixer(work_dir),
            fixer_hook.read_open_asks,
            settings,
            fixer_hook.record_to_stage,
            hooks=supervise_ports.SuperviseHooks(stopped=lambda: bool(forwarded), notify=notify),
        )
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
