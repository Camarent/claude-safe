"""vibe_token_writer: writes the short-lived token of the user's Vibe sign-in to the file of one session. Runs on the host, with the Python of Vibe.

Vibe's own OidcService reads, renews and saves the sign-in, under Vibe's own locks, so the user's Vibe stays signed in. Only the fields KEPT go to the
session: no refresh token and no access token (Vibe sends the ID token to the API and nothing else).
It imports nothing of the pipeline: Vibe's Python does not have it.
stdin: JSON {"place", "entry", "size", "min_life_s", "store", "read_lock", "read_lock_wait_s"}. stdout: JSON {"expires_at"} or {"error"}, never a token.
"""

import asyncio
import contextlib
import fcntl
import importlib
import json
import os
import sys
import time

KEPT = ("version", "issuer", "client_id", "audience", "subject", "id_token", "id_token_expires_at", "tenant")
FILE_VERSION = 1  # the format of Vibe's token file
LOCK_POLL_S = 0.01


class WriterError(Exception):
    """Why no token was written; its text holds no secret."""


def session_text(bundle, entry, size) -> bytes:
    """-> the token file of a session from the whole BUNDLE of the sign-in: SIZE bytes, spaces at the end."""
    kept = {name: bundle[name] for name in KEPT}
    kept.update(access_token="", refresh_token=None, expires_at=bundle["id_token_expires_at"])  # nosec B106  # KEEP: an empty field, no password
    text = json.dumps({"version": FILE_VERSION, "entries": {entry: json.dumps(kept)}}).encode()
    if len(text) > size:
        raise WriterError("the token is larger than the file of a session")
    return text.ljust(size)


async def fresh(service, min_life_s, now=time.time):
    """-> the tokens of SERVICE (Vibe's OidcService) with an ID token that lives longer than MIN_LIFE_S, renewed when needed."""
    tokens = await service.access_tokens(require_fresh_id_token=True)
    if tokens.id_token_expires_at - now() <= min_life_s:
        tokens = await service.access_tokens(force_refresh=True, require_fresh_id_token=True)
    return tokens


@contextlib.contextmanager
def read_lock(path, wait_s):
    """Hold the lock Vibe takes on PATH while it reads the token file, so no reader sees half of two tokens. The session can hold it too, or put something
    else there: after WAIT_S seconds the block runs without it, which harms only that session."""
    handle = -1
    with contextlib.suppress(OSError):
        handle = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        end = time.monotonic() + wait_s
        while handle >= 0:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= end:
                    break
                time.sleep(LOCK_POLL_S)
        yield
    finally:
        if handle >= 0:
            os.close(handle)


def write(place, text) -> None:
    """Write TEXT over the file PLACE, which exists: the sandbox shows this very file, so it cannot be replaced."""
    handle = os.open(place, os.O_WRONLY | os.O_NOFOLLOW)
    try:
        if os.pwrite(handle, text, 0) != len(text):
            raise WriterError("the token file was written in part")
    finally:
        os.close(handle)


def not_in_file(store, entry) -> str:
    """-> why the token file STORE holds no sign-in under ENTRY, "" when it does. Only the names of its entries are looked at."""
    try:
        with open(store, encoding="utf-8") as f:
            entries = json.load(f)["entries"]
    except FileNotFoundError:
        return "Vibe has no token file, its sign-in may be in the keyring of the system, which the pipeline does not read"
    except (OSError, ValueError, KeyError, TypeError):
        return "the token file of Vibe cannot be read"
    if entry in entries:
        return ""
    found = any(str(name).startswith(f"{entry}:") for name in entries)
    return "Vibe kept the sign-in as a fallback of the keyring, which the pipeline does not read" if found else "the token file of Vibe holds no sign-in"


def answer(request, service, known_errors=()) -> dict:
    """-> what stdout gets. KNOWN_ERRORS: the exceptions of Vibe whose text is made to be shown; of any other one only the type is named."""
    try:
        if why := not_in_file(request["store"], request["entry"]):
            raise WriterError(why)
        tokens = asyncio.run(fresh(service(), request["min_life_s"]))
        bundle = json.loads(tokens.model_dump_json())
        text = session_text(bundle, request["entry"], request["size"])
        with read_lock(request["read_lock"], request["read_lock_wait_s"]):
            write(request["place"], text)
    except (WriterError, *known_errors) as e:
        return {"error": str(e)}
    except Exception as e:  # noqa: BLE001  # KEEP: the text of a library error can hold the request with its token
        return {"error": f"the sign-in could not be read or renewed ({type(e).__name__})"}
    return {"expires_at": bundle["id_token_expires_at"]}


def main() -> None:
    request = json.load(sys.stdin)
    try:
        oidc = importlib.import_module("vibe.setup.auth._oidc_service")
        found = answer(request, oidc.OidcService.from_env, (oidc.OidcError, oidc.OidcStorageError))
    except (ImportError, AttributeError) as e:
        found = {"error": f"this version of Vibe has no sign-in the pipeline knows ({type(e).__name__})"}
    print(json.dumps(found))


if __name__ == "__main__":
    main()
