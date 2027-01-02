"""gate_hide: runs a Test line or a gate command with the sign-in folders of the host hidden.

These commands run code that a session wrote, outside of its sandbox and with the home folder of the user. Each folder of GATE_HIDDEN_DIRS (and the Vibe home
that ENV_SIGN_IN_HOME names) is an empty one for them; the files, the network and the environment stay as they are. Two things differ inside: no program gets
more rights (sudo), and no second sandbox starts. So a project that needs one (_own_sandbox: a browser has its own, and so have the tests of the pipeline) runs
its commands with nothing hidden.
LIMIT: it hides files. A program that asks a service outside, such as the service manager of the user, to read one still gets it.
What a command prints loses the known forms of secrets, because the note of a red one goes into the brief of the next session.
note() is the line that says when nothing is hidden."""

import functools
import os
import shutil
import subprocess

from . import secret_mask
from .configuration import ConfigError, own_browser_tests, project, ux_flows, workspace_of
from .configuration.gate_runs import (
    GATE_HIDDEN_DIRS,
    GATE_HIDE_TIMEOUT_S,
    GATE_NO_SANDBOX,
    GATE_NOT_HIDDEN_NOTE,
    GATE_OWN_SANDBOX_BROWSER,
    GATE_OWN_SANDBOX_PIPELINE,
)
from .configuration.pipeline_repo import pipeline_repo_settings
from .configuration.sandbox import SANDBOX_CMD
from .vibe_sign_in import own_store, redacted


def folders() -> tuple[str, ...]:
    """-> the sign-in folders of this host that hold something, resolved: a folder can be a link."""
    home = os.path.expanduser("~")
    named = [*(os.path.join(home, name) for name in GATE_HIDDEN_DIRS), *filter(None, (own_store(),))]
    real = [p for p in map(os.path.realpath, named) if os.path.isdir(p)]
    return tuple(p for p in dict.fromkeys(real) if _filled(p))


def _filled(folder) -> bool:
    try:
        return bool(os.listdir(folder))  # empty: hidden already, by the gate this process runs in
    except OSError:
        return False


def _argv(hidden) -> list[str]:
    return [SANDBOX_CMD, "--dev-bind", "/", "/", *(word for folder in hidden for word in ("--tmpfs", folder)), "--"]


@functools.cache
def _works(hidden) -> bool:
    """Whether this host starts a command that way; asked once per process."""
    try:
        return subprocess.run([*_argv(hidden), "true"], capture_output=True, timeout=GATE_HIDE_TIMEOUT_S, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _starts(argv, cwd, env) -> bool:
    """Whether the program of ARGV is there. Without it the command runs as it is, so its caller sees the error of a missing program."""
    program = os.path.join(cwd or os.curdir, argv[0]) if os.sep in argv[0] else argv[0]
    return shutil.which(program, path=(os.environ if env is None else env).get("PATH")) is not None


def _own_sandbox(folder) -> str:
    """-> why the commands of the project FOLDER belongs to start a sandbox of their own, "" when nothing says so. A job worktree counts as its project:
    the session of the job can write the settings file of the worktree, not the one of the project."""
    workspace = workspace_of(folder)
    if not workspace:
        return ""
    if pipeline_repo_settings(workspace):
        return GATE_OWN_SANDBOX_PIPELINE
    try:
        cfg = project(workspace)
    except ConfigError:  # the step itself stops on it
        return ""
    return GATE_OWN_SANDBOX_BROWSER if own_browser_tests(cfg) or cfg.get("serve_commands") or ux_flows(cfg) else ""


def _why_not(hidden, folder) -> str:
    """-> why the commands in FOLDER run with the folders HIDDEN in sight, "" when they are hidden."""
    return _own_sandbox(folder) or ("" if _works(hidden) else GATE_NO_SANDBOX)


def words(argv, cwd=None, env=None, folder=None) -> list[str]:
    """-> ARGV with the words in front of it that hide the sign-in folders; ARGV itself when there is nothing to hide or it must not (_why_not).
    FOLDER: a folder of the project, for a CWD that does not lie in it (a throwaway checkout)."""
    hidden = folders()
    return [*_argv(hidden), *argv] if argv and hidden and _starts(argv, cwd, env) and not _why_not(hidden, folder or cwd or os.curdir) else list(argv)


def note(folder) -> str:
    """-> the line for the output of a gate step of the project in FOLDER when its commands can see the sign-in folders, else ""."""
    hidden = folders()
    why = _why_not(hidden, folder) if hidden else ""
    return GATE_NOT_HIDDEN_NOTE.format(why=why, folders=", ".join(hidden)) if why else ""


def masked(text) -> str:
    """-> the output TEXT of a command (None stays None) without tokens, keys and passwords of a known form."""
    return secret_mask.masked(redacted(text), secret_mask.CREDENTIAL_PATTERNS) if text else text
