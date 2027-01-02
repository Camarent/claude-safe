"""vibe_sign_in: a Vibe session on the user's browser sign-in, without the sign-in itself.

The session gets one file in its private Vibe home: the ID token, which lives minutes, and no refresh token. The program vibe_token_writer writes it on
the host and renews it there, before the session and while it runs; this process never holds a token.
- uses_sign_in(home): whether the user's Vibe is signed in by browser, or uses an API key.
- kept(cmd, home, session_home): a context that gives the session its token and keeps it fresh. The entry points wave.py and plan.py pass it to the
  routed session; without it a run knows only the API key.
- redacted(value), redact_file(path), copy_redacted(source, place): no token leaves a session in its result or a file the pipeline takes from it.
The store is the Vibe home of the user, or the one ENV_SIGN_IN_HOME names, which holds a sign-in of its own for the pipeline.
"""

import contextlib
import fcntl
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Generator
from dataclasses import dataclass
from typing import Any

from .configuration import VIBE_ENV_ALLOW
from .configuration.vibe_sign_in import (
    ENV_SIGN_IN_HOME,
    SIGN_IN_ADVICE,
    SIGN_IN_ADVICE_HOME,
    SIGN_IN_CHOICE,
    SIGN_IN_ENTRY,
    SIGN_IN_ENV,
    SIGN_IN_FAILED_MARK,
    SIGN_IN_FILE_BYTES,
    SIGN_IN_JOIN_S,
    SIGN_IN_JWT_RE,
    SIGN_IN_MECHANISM,
    SIGN_IN_MECHANISM_RECORD,
    SIGN_IN_MIN_LIFE_S,
    SIGN_IN_READ_LOCK_FORM,
    SIGN_IN_READ_LOCK_WAIT_S,
    SIGN_IN_REDACTED,
    SIGN_IN_RETRY_S,
    SIGN_IN_TOKENS,
    SIGN_IN_TURN,
    SIGN_IN_TURN_POLL_S,
    SIGN_IN_TURN_WAIT_S,
    SIGN_IN_WRITER,
    SIGN_IN_WRITER_TIMEOUT_S,
)

VIBE_DIR = ".vibe"  # the user's Vibe home, below the home folder
VIBE_HOME_ENV = "VIBE_HOME"  # env of Vibe that names its home


class SignInError(Exception):
    """No valid token for a session; the text says why and holds no secret."""


@dataclass(slots=True)
class Token:
    """The token of a running session: when it ends, and why the last try to renew it failed ("" when it did not)."""

    expires_at: float
    problem: str = ""

    def error(self) -> str:
        """-> the error of a run whose token ended, "" while it is valid."""
        return failure(f"it expired while the session ran: {self.problem or 'not renewed in time'}") if time.time() >= self.expires_at else ""


Writer = Callable[..., float]  # (cmd, place) -> when the token it wrote ends; raises SignInError


def own_store() -> str:
    """-> the Vibe home with a sign-in of its own for the pipeline, "" when the host sets none."""
    named = os.environ.get(ENV_SIGN_IN_HOME, "")
    return os.path.abspath(os.path.expanduser(named)) if named else ""


def failure(why) -> str:
    """-> the error of a run without a valid token: WHY and what the user does about it."""
    own = own_store()
    return f"{SIGN_IN_FAILED_MARK} {why}; {SIGN_IN_ADVICE.format(home=SIGN_IN_ADVICE_HOME.format(folder=own) if own else '')}"


def uses_sign_in(home) -> bool:
    """Whether the Vibe of the user at HOME works with the browser sign-in. As Vibe decides for a headless run: the choice it recorded counts, also when a
    key file is there too; without a record a stored sign-in comes before a key. A host that names a sign-in of the pipeline uses that one."""
    if own_store():
        return True
    folder = os.path.join(home, VIBE_DIR)
    try:
        with open(os.path.join(folder, SIGN_IN_CHOICE), encoding="utf-8") as f:
            record = json.load(f)
    except (OSError, ValueError):
        record = None
    chosen = record.get("mechanism") if isinstance(record, dict) else None
    return chosen == SIGN_IN_MECHANISM if chosen else os.path.isfile(os.path.join(folder, SIGN_IN_TOKENS))


def session_files(session_home) -> list[str]:
    """-> the files of the sign-in in the Vibe home of a session, which it reads and must not change."""
    return [os.path.join(session_home, name) for name in (SIGN_IN_TOKENS, SIGN_IN_CHOICE)]


def _python_of(cmd) -> str:
    """-> the Python that runs the vibe command CMD, from the first line of its program: only that one has Vibe's own code."""
    program = shutil.which(cmd[0]) or ""
    try:
        with open(program, "rb") as f:
            first = f.readline().decode(errors="replace").strip()
    except OSError:
        raise SignInError(f"the program `{cmd[0]}` was not found") from None
    python = first.removeprefix("#!").strip()
    if not first.startswith("#!") or not os.path.isabs(python) or not os.path.basename(python).startswith("python"):
        raise SignInError(f"`{program}` is no Python program, so its sign-in cannot be renewed")
    return python


@contextlib.contextmanager
def _turn() -> Generator[int]:
    """Wait until no other pipeline process of the host renews -> the locked file. Vibe has a lock of its own, but after 30 s it goes on without it, and two
    exchanges of one refresh token sign the user out. The writer inherits the file, so the lock holds as long as it lives, also when this process dies."""
    path = os.path.join(os.path.expanduser("~"), SIGN_IN_TURN)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handle = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        end = time.monotonic() + SIGN_IN_TURN_WAIT_S
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise SignInError("another pipeline process still renews it") from None
            time.sleep(SIGN_IN_TURN_POLL_S)
        yield handle
    finally:
        os.close(handle)


def write_token(cmd, place) -> float:
    """Have vibe_token_writer write a fresh token to PLACE, one call at a time on the host -> when it ends. It renews only a token with little life left, so
    a call that had to wait for another one finds the new token and exchanges nothing."""
    with _turn() as turn:
        if not os.path.exists(place):
            raise SignInError("the session has ended")  # while this call waited: no renewal without a session
        return _run_writer(cmd, place, turn)


def _run_writer(cmd, place, turn) -> float:
    """The call of write_token. The writer runs in a session of its own and a Ctrl-C leaves it alone (subprocess.run would kill it): a renewal cut between the
    exchange and the save would sign the user out. Only the time limit ends it. TURN: the lock it holds on to."""
    store = own_store() or os.path.join(os.path.expanduser("~"), VIBE_DIR)
    request = {
        "place": place,
        "entry": SIGN_IN_ENTRY,
        "size": SIGN_IN_FILE_BYTES,
        "min_life_s": SIGN_IN_MIN_LIFE_S,
        "store": os.path.join(store, SIGN_IN_TOKENS),
        "read_lock": os.path.join(os.path.dirname(place), SIGN_IN_READ_LOCK_FORM.format(name=os.path.basename(place))),
        "read_lock_wait_s": SIGN_IN_READ_LOCK_WAIT_S,
    }
    env = {**{k: os.environ[k] for k in VIBE_ENV_ALLOW if k in os.environ}, **SIGN_IN_ENV, VIBE_HOME_ENV: store}
    writer = os.path.join(os.path.dirname(os.path.abspath(__file__)), SIGN_IN_WRITER)
    try:
        pipe = subprocess.PIPE
        proc = subprocess.Popen(
            [_python_of(cmd), "-I", writer],
            stdin=pipe,
            stdout=pipe,
            stderr=subprocess.DEVNULL,
            env=env,
            text=True,
            start_new_session=True,
            pass_fds=(turn,),
        )
        try:
            out, _ = proc.communicate(json.dumps(request), timeout=SIGN_IN_WRITER_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        found = json.loads(out)
        if "error" in found:
            raise SignInError(redacted(str(found["error"])))
        return float(found["expires_at"])
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SignInError(f"the token writer did not run ({type(e).__name__})") from None
    except (ValueError, KeyError, TypeError):
        raise SignInError("the token writer gave no answer") from None


def _renew(stop, token, renewed) -> None:
    """Call RENEWED whenever TOKEN has SIGN_IN_MIN_LIFE_S left, until STOP is set; a failed try is made again."""
    while not stop.wait(max(token.expires_at - SIGN_IN_MIN_LIFE_S - time.time(), SIGN_IN_RETRY_S)):
        try:
            token.expires_at = renewed()
            token.problem = ""
        except (SignInError, OSError, RuntimeError) as e:
            token.problem = str(e) if isinstance(e, SignInError) else type(e).__name__


@contextlib.contextmanager
def kept(cmd, home, session_home, writer: Writer = write_token) -> Generator[Token | None]:
    """The token of one session in its Vibe home SESSION_HOME, renewed on the host as long as the context is open and removed at its end.
    None when the user's Vibe at HOME works with an API key. Raises SignInError when there is no valid sign-in, or the host cannot hand its token on."""
    if not uses_sign_in(home):
        yield None
        return
    place, mechanism = session_files(session_home)
    stop = threading.Event()
    try:
        try:
            with open(mechanism, "w", encoding="utf-8") as f:
                json.dump(SIGN_IN_MECHANISM_RECORD, f)
            os.close(os.open(place, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            token = Token(writer(cmd, place))
            keeper = threading.Thread(target=_renew, args=(stop, token, lambda: writer(cmd, place)), daemon=True, name="vibe-sign-in")
            keeper.start()
        except (OSError, RuntimeError) as e:  # a full disk, no thread left
            raise SignInError(f"the token could not be handed to the session ({type(e).__name__})") from None
        try:
            yield token
        finally:
            stop.set()
            keeper.join(SIGN_IN_JOIN_S)
    finally:
        with contextlib.suppress(OSError):
            os.remove(place)  # a writer that still runs opens no new file


def redacted(value) -> Any:
    """-> VALUE (text, or lists and dicts of it) without any token in it."""
    if isinstance(value, str):
        return re.sub(SIGN_IN_JWT_RE, SIGN_IN_REDACTED, value)
    if isinstance(value, dict):
        return {k: redacted(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(redacted(v) for v in value)
    return value


def redact_file(path) -> None:
    """Take any token out of the text file PATH; a missing file and a link are left."""
    if path and os.path.isfile(path) and not os.path.islink(path):
        text = _text(path)
        if (clean := redacted(text)) != text:
            _write(path, clean)


def copy_redacted(source, place) -> None:
    """Copy the file SOURCE, which a session wrote, to PLACE without any token: PLACE never holds one."""
    _write(place, redacted(_text(source)))


def _text(path) -> str:
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
        return f.read()


def _write(path, text) -> None:
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(text)
