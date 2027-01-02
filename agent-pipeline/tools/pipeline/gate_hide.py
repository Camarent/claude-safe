"""gate_hide: runs a Test line or a gate command with the sign-in folders of the host hidden.

These commands run code that a session wrote, outside of its sandbox and with the home folder of the user. Each folder of GATE_HIDDEN_DIRS (and the Vibe home
that ENV_SIGN_IN_HOME names) is an empty one for them; the files, the network and the environment stay as they are. Two things differ inside: no program gets
more rights (sudo), and no second sandbox starts.
LIMIT: it hides files. A program that asks a service outside, such as the service manager of the user, to read one still gets it.
What a command prints loses the known forms of secrets, because the note of a red one goes into the brief of the next session.
A host that starts no sandbox hides nothing: note() says so."""

import functools
import os
import shutil
import subprocess

from .backlog_message import CREDENTIAL_PATTERNS, REMOVED
from .configuration.gate_runs import GATE_HIDDEN_DIRS, GATE_HIDE_TIMEOUT_S, GATE_NOT_HIDDEN_NOTE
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


def words(argv, cwd=None, env=None) -> list[str]:
    """-> ARGV with the words in front of it that hide the sign-in folders; ARGV itself when there is nothing to hide or this host cannot."""
    hidden = folders()
    return [*_argv(hidden), *argv] if argv and hidden and _starts(argv, cwd, env) and _works(hidden) else list(argv)


def note() -> str:
    """-> the line for the output of a gate step on a host that cannot hide the folders, else ""."""
    hidden = folders()
    return GATE_NOT_HIDDEN_NOTE.format(folders=", ".join(hidden)) if hidden and not _works(hidden) else ""


def masked(text) -> str:
    """-> the output TEXT of a command (None stays None) without tokens, keys and passwords of a known form."""
    if not text:
        return text
    text = redacted(text)
    for pattern in CREDENTIAL_PATTERNS:
        text = pattern.sub(REMOVED, text)
    return text
