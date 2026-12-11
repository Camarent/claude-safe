"""The fixer launch of a run: the composition root (wave.py) calls launch before cli_wave.main.

For a run or feature with a stage name, launch runs the driver as a child process (the running interpreter, the same script, the same arguments, the ENV_FIXER_CHILD marker) under fixer_hook.supervise, and forwards SIGTERM, SIGINT and SIGHUP to the child. The stage folder, the fixer session cwd and the report paths come from the --dir argument. Every other call returns None, and main runs in process as before.
"""

import os
import signal
import subprocess
import sys

from pipeline import fixer_hook
from pipeline.configuration import ENV_FIXER_CHILD, FIXER_CHILD_ON, NO_FIXER_FLAG, WAVE_MODES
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


def launch(args, script, environ, spawn=None, make_fixer=fixer_hook.run_fixer_in):
    """-> the exit code of the supervised run of ARGS (the wave arguments), or None when the run goes in process.

    None when environ has the ENV_FIXER_CHILD marker, the args are not a run or feature call, no stage name is given, the call is a dry run, the --no-fixer option is set, or the fixer setting of the --dir folder is off.
    SCRIPT is the file the parent runs (made absolute here, the child runs in the --dir folder); SPAWN starts the child (Popen-like: wait, send_signal; None -> subprocess.Popen, looked up at call time) and MAKE_FIXER(work_dir) -> the fixer runner. Both are injected.
    """
    if environ.get(ENV_FIXER_CHILD) or DRY_RUN_FLAG in args or not args or args[0] not in WAVE_MODES:
        return None
    name = fixer_hook.stage_of(args)
    if name is None:
        return None
    work_dir = dir_of(args)
    settings = fixer_hook.fixer_settings(work_dir, NO_FIXER_FLAG not in args)
    if not settings.enabled:
        return None
    stage = os.path.join(work_dir, fixer_hook.stage_dir_of(name))
    cmd = [sys.executable, os.path.abspath(script), *args]
    child_env = {**environ, ENV_FIXER_CHILD: FIXER_CHILD_ON}
    start = spawn if spawn is not None else subprocess.Popen
    running: list = []  # the child now running (empty between runs): the target of the forwarded signals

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
        running[-1].send_signal(signum)

    previous = {sig: signal.signal(sig, forward) for sig in FORWARDED_SIGNALS}
    try:
        return fixer_hook.supervise(stage, run_driver, make_fixer(work_dir), fixer_hook.read_open_asks, settings, fixer_hook.record_to_stage)
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
