"""Connect to a Unix socket whose server may still be starting."""

import socket
import time

POLL_SECONDS = 0.02


def connect_when_ready(path: str, within: float = 30) -> socket.socket:
    """Return a connected AF_UNIX socket to `path`.

    A server that has bound but not yet listened refuses the connection, and a
    server that has not bound yet leaves no file: both are retried every
    POLL_SECONDS until `within` seconds have passed, then the last error is re-raised.
    The caller owns the returned socket.
    """
    deadline = time.monotonic() + within
    while True:
        sock = socket.socket(socket.AF_UNIX)
        try:
            sock.connect(path)
        except (ConnectionRefusedError, FileNotFoundError):
            sock.close()
            if time.monotonic() > deadline:
                raise
            time.sleep(POLL_SECONDS)
            continue
        except BaseException:
            sock.close()
            raise
        return sock
