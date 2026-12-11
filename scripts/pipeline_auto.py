"""Start a planned stage or feature in auto permission mode (opt-in).

Sets the headless-session flags to the full default flags (allowlists kept) with the permission mode switched to auto (the default mode is replaced), then execs
`cs-wave <args>`. The args must start with `feature` or `run`.

The wave runs under the auto-fixer pause hook (pipeline/fixer_hook.py): when it exits blocked with open asks, one fixer session runs and the wave is relaunched.
`--no-fixer` (stripped before the wave args) or the project setting `fixer.enabled` false keeps the plain exec of the wave.

    python3 -I scripts/pipeline_auto.py run NAME

Old aliases, still accepted: `feature --feature F` and `run --stage S`.
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# bootstrap only: the tools folder cannot come from pipeline.configuration, which is the module this line makes importable (as scripts/host_agents.py does)
# the pipeline imports below must run after this sys.path insert
sys.path.insert(0, os.path.join(ROOT, "agent-pipeline", "tools"))
from pipeline import fixer_hook
from pipeline.configuration import (
    CS_WAVE,
    DEFAULT_FLAGS,
    ENV_CLAUDE_FLAGS,
    NO_FIXER_FLAG,
    NO_TERMINAL_NOTE,
    PERMISSION_MODE_AUTO,
    PERMISSION_MODE_DEFAULT,
    PERMISSION_MODE_FLAG,
    WAVE_MODES,
)


def auto_flags(base=DEFAULT_FLAGS):
    """-> the full default flags (BASE_FLAGS plus the Bash allowlist and other allows) with the permission mode replaced by auto."""
    default = f"{PERMISSION_MODE_FLAG} {PERMISSION_MODE_DEFAULT}"
    if default not in base:
        raise ValueError(f"BASE_FLAGS have no {default!r}; cannot switch to auto mode")
    return base.replace(default, f"{PERMISSION_MODE_FLAG} {PERMISSION_MODE_AUTO}", 1)


def plan(args, environ):
    """-> (argv, env) for the cs-wave call; raises ValueError on a bad first word."""
    if not args or args[0] not in WAVE_MODES:
        raise ValueError(f"first argument must be one of {', '.join(WAVE_MODES)}")
    env = dict(environ)
    env[ENV_CLAUDE_FLAGS] = auto_flags()
    return [CS_WAVE, *args], env


def _is_tty(stream):
    """True when the stream is a terminal; a missing or closed stream (None, closed fd) is not one."""
    try:
        return stream.isatty()
    except (AttributeError, ValueError, OSError):
        return False


def run_under_hook(cmd, env, stage, settings):
    """-> the exit code of the wave cmd, run as a child process under the fixer pause hook for the stage folder STAGE."""

    def run_driver():
        return subprocess.run(cmd, env=env, check=False).returncode

    return fixer_hook.supervise(stage, run_driver, fixer_hook.run_fixer, fixer_hook.read_open_asks, settings, fixer_hook.record_to_stage)


def main(argv=None, environ=None):
    args = sys.argv[1:] if argv is None else argv
    use_fixer = NO_FIXER_FLAG not in args
    args = [a for a in args if a != NO_FIXER_FLAG]
    try:
        cmd, env = plan(args, os.environ if environ is None else environ)
    except ValueError as exc:
        print(f"pipeline_auto: {exc}", file=sys.stderr)
        return 2
    if not _is_tty(sys.stdin) and not _is_tty(sys.stdout):
        sys.stderr.write(NO_TERMINAL_NOTE)
        sys.stderr.flush()
    name = fixer_hook.stage_of(args)
    settings = fixer_hook.fixer_settings(os.getcwd(), use_fixer) if use_fixer and name is not None else None
    if settings is None or not settings.enabled:
        os.execve(cmd[0], cmd, env)  # replaces this process; returns only on error (raises OSError)
    else:
        return run_under_hook(cmd, env, fixer_hook.stage_dir_of(name), settings)


if __name__ == "__main__":
    sys.exit(main())
