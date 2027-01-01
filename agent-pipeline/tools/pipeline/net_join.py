"""net_join: the first program inside the network namespace of a sandboxed session. It runs as a file, with the standard library only.

net_join.py FD [NAME=VALUE ...] -- COMMAND...
It opens a listening socket on the loopback address of the namespace, hands it to the filter outside (net_filter) over the socket FD, sets each variable
NAME ({proxy} in VALUE: the address of that socket) and turns into COMMAND. So no part of the filter runs where the session could change it."""

import os
import socket
import sys

LOOPBACK = "127.0.0.1"


def main(argv) -> None:
    split = argv.index("--")
    command = argv[split + 1 :]
    with socket.socket(fileno=int(argv[0])) as control, socket.create_server((LOOPBACK, 0)) as listener:
        socket.send_fds(control, [b"L"], [listener.fileno()])
        proxy = f"http://{LOOPBACK}:{listener.getsockname()[1]}"
    for name, _, value in (pair.partition("=") for pair in argv[1:split]):
        os.environ[name] = value.replace("{proxy}", proxy)
    os.execvp(command[0], command)


if __name__ == "__main__":
    main(sys.argv[1:])
