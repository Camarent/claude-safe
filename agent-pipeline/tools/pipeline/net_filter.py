"""net_filter: the one way out of the network namespace of a sandboxed agent session, whatever agent program runs there.

The sandbox gives the session a network namespace with nothing but a loopback device. filtered(hosts) is a context that gives the words to put in front of
the command inside it, and runs a small HTTP proxy in a thread of this process, outside. The proxy listens on a socket that net_join opens inside and hands
over. It opens a tunnel only
- for `CONNECT <host>:443` with <host> one of HOSTS, compared as text before any name is looked up: no DNS question of the session leaves;
- when the TLS hello in the tunnel names that same host and has no encrypted part: the address may belong to a shared front server that serves other
  sites too.
The TLS connection itself is between the session and the host; the proxy sees no key and no content.

The thread ends with the context, and with this process: there is no proxy process and no socket file to leave behind.
LIMIT: what the session sends to an allowed host is not looked at. This module closes no network: without the namespace it is only a proxy.
"""

import asyncio
import contextlib
import io
import os
import socket
import sys
import threading
import weakref
from collections.abc import Awaitable, Callable, Generator, Sequence
from typing import NamedTuple

from . import net_join
from .configuration.net_filter import (
    NET_CHUNK_BYTES,
    NET_HEAD_MAX_BYTES,
    NET_MAX_CONNECTIONS,
    NET_OPEN_TIMEOUT_S,
    NET_PORT,
    NET_PROXY_ENV,
    NET_RECORD_MAX_BYTES,
)

Dial = Callable[[str, int], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]
TLS_HANDSHAKE, TLS_CLIENT_HELLO = b"\x16", b"\x01"  # the record type and the message type
RECORD_HEAD_BYTES = 5  # type, version and size of a TLS record
HELLO_FIXED_BYTES = 34  # version and random, in front of the first variable part
SERVER_NAME, ENCRYPTED_HELLO = 0, 0xFE0D  # extension numbers
HOST_NAME = b"\x00"  # the one kind of name a server_name extension holds
NEXT_ROUND_S = 0  # a sleep of this length lets the event loop run one round
UNIX_SOCKETS = "/proc/net/unix"
UNIX_PATH_FIELD = 7  # the fields in front of the path in a line of that file


class RefusedError(Exception):
    """A connection the filter does not let through; the text is the reason."""


class Joined(NamedTuple):
    """The WORDS in front of a command that runs inside the namespace, and the file descriptors FDS they inherit."""

    words: list[str]
    fds: tuple[int, ...]


def _exactly(data: io.BytesIO, count) -> bytes:
    found = data.read(count)
    if len(found) != count:
        raise RefusedError("the TLS hello is damaged")
    return found


def _vector(data: io.BytesIO, width) -> bytes:
    """-> the next part of DATA, whose length is in the WIDTH bytes in front of it."""
    return _exactly(data, int.from_bytes(_exactly(data, width), "big"))


def _parts(block) -> Generator[io.BytesIO]:
    """BLOCK as a stream, given again until all of it is read."""
    data = io.BytesIO(block)
    while data.tell() < len(block):
        yield data


def _check_hello(message, host) -> None:
    """Raise RefusedError unless MESSAGE is one whole TLS client hello that names HOST, only HOST, and has no encrypted hello."""
    data = io.BytesIO(message)
    if _exactly(data, 1) != TLS_CLIENT_HELLO:
        raise RefusedError("the tunnel does not start with a TLS hello")
    hello = io.BytesIO(_vector(data, 3))
    if data.read(1):
        raise RefusedError("the TLS hello is not alone")
    _exactly(hello, HELLO_FIXED_BYTES)
    for width in (1, 2, 1):  # session id, ciphers, compression
        _vector(hello, width)
    names = []
    for extension in _parts(_vector(hello, 2)):
        number, value = int.from_bytes(_exactly(extension, 2), "big"), _vector(extension, 2)
        if number == ENCRYPTED_HELLO:
            raise RefusedError("the TLS hello has an encrypted part")
        if number == SERVER_NAME:
            names += [(_exactly(entry, 1), _vector(entry, 2).lower()) for entry in _parts(_vector(io.BytesIO(value), 2))]
    if names != [(HOST_NAME, host.encode())]:
        raise RefusedError(f"the TLS hello does not name {host}")


async def _asked_host(reader, hosts) -> str:
    """-> the host of HOSTS the client asks a tunnel to."""
    try:
        head = await reader.readuntil(b"\r\n\r\n")
    except asyncio.LimitOverrunError as err:
        raise RefusedError("the request is too long") from err
    words = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
    host = next((h for h in hosts if words[:2] == ["CONNECT", f"{h}:{NET_PORT}"]), None)
    if host is None:
        raise RefusedError(f"this sandbox reaches only {', '.join(hosts) or 'no host'} on port {NET_PORT}")
    return host


async def _hello(reader, host) -> bytes:
    """-> the first TLS record of the client, which holds its whole hello for HOST."""
    head = await reader.readexactly(RECORD_HEAD_BYTES)
    size = int.from_bytes(head[3:], "big")
    if head[:1] != TLS_HANDSHAKE or size > NET_RECORD_MAX_BYTES:
        raise RefusedError("the tunnel does not start with a TLS hello")
    message = await reader.readexactly(size)
    _check_hello(message, host)
    return head + message


async def _copy(reader, writer) -> None:
    while chunk := await reader.read(NET_CHUNK_BYTES):
        writer.write(chunk)
        await writer.drain()


async def _end(tasks) -> None:
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def _tunnel(client, remote) -> None:
    """Copy both ways until one side ends. CLIENT, REMOTE: (reader, writer)."""
    copies = [asyncio.create_task(_copy(client[0], remote[1])), asyncio.create_task(_copy(remote[0], client[1]))]
    try:
        await asyncio.wait(copies, return_when=asyncio.FIRST_COMPLETED)
    finally:
        await _end(copies)


async def _connection(client, hosts, dial: Dial) -> None:
    """Serve one connection of the session: the checks, then the tunnel."""
    reader, writer = client
    remote = None
    try:
        async with asyncio.timeout(NET_OPEN_TIMEOUT_S):
            try:
                host = await _asked_host(reader, hosts)
                remote = await dial(host, NET_PORT)
            except (RefusedError, OSError) as err:
                status = "403 Forbidden" if isinstance(err, RefusedError) else "502 Bad Gateway"
                text = f"{err}\n".encode()
                writer.write(f"HTTP/1.1 {status}\r\nContent-Length: {len(text)}\r\nConnection: close\r\n\r\n".encode() + text)
                await writer.drain()
                return
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            remote[1].write(await _hello(reader, host))
        await _tunnel(client, remote)
    except (RefusedError, OSError, EOFError):  # a hello that is refused, a side that went away or took too long: the connection closes
        pass
    finally:
        for end in (writer, *(remote[1:] if remote else ())):
            end.close()


async def _handed_over(control) -> socket.socket | None:
    """-> the listening socket net_join sends over CONTROL; None when it ended without one."""
    loop, ready = asyncio.get_running_loop(), asyncio.Event()
    control.setblocking(False)
    loop.add_reader(control, ready.set)
    try:
        await ready.wait()
    finally:
        loop.remove_reader(control)
    _data, fds, _flags, _from = socket.recv_fds(control, 1, 1)
    return socket.socket(fileno=fds[0]) if fds else None


async def _serve(control, hosts, dial: Dial) -> None:
    """Take the listening socket from CONTROL and serve its connections until this task is cancelled."""
    with control:
        listener = await _handed_over(control)
    if listener is None:
        return
    running: set[asyncio.Task] = set()
    ends: weakref.WeakSet = weakref.WeakSet()  # the writers of both sides of every connection

    async def opened(host, port):
        remote = await dial(host, port)
        ends.add(remote[1])
        return remote

    def client(reader, writer):
        ends.add(writer)
        if len(running) >= NET_MAX_CONNECTIONS:
            writer.close()
            return
        task = asyncio.create_task(_connection((reader, writer), hosts, opened))
        running.add(task)
        task.add_done_callback(running.discard)

    server = await asyncio.start_server(client, sock=listener, limit=NET_HEAD_MAX_BYTES)
    try:
        await asyncio.Event().wait()
    finally:
        server.close()
        while tasks := asyncio.all_tasks() - {asyncio.current_task()}:  # also a connection that is just being accepted
            await _end(tasks)
        for end in list(ends):
            end.transport.abort()  # a close would wait for a side that reads no more
        await asyncio.sleep(NEXT_ROUND_S)  # the loop closes the sockets then


def _run(loop, task) -> None:
    try:
        with contextlib.suppress(asyncio.CancelledError):
            loop.run_until_complete(task)
    finally:
        loop.close()


@contextlib.contextmanager
def filtered(hosts: Sequence[str], proxy_env: Sequence[tuple[str, str]] = NET_PROXY_ENV, dial: Dial = asyncio.open_connection) -> Generator[Joined]:
    """The words that start a command inside a network namespace so that it reaches HOSTS (lower-case names; none: no host at all) and nothing else.
    PROXY_ENV: the variables (name, value) the command gets, {proxy} in a value is the address of the proxy. DIAL opens a connection to an allowed host."""
    ours, theirs = socket.socketpair()
    loop = asyncio.new_event_loop()
    task = loop.create_task(_serve(ours, tuple(hosts), dial))
    thread = threading.Thread(target=_run, args=(loop, task), name="net-filter", daemon=True)
    with ours, theirs:
        thread.start()
        try:
            pairs = [f"{name}={value}" for name, value in proxy_env]
            yield Joined([sys.executable, "-I", os.path.abspath(net_join.__file__), str(theirs.fileno()), *pairs, "--"], (theirs.fileno(),))
        finally:
            with contextlib.suppress(RuntimeError):  # the loop has ended by itself: no socket was handed over
                loop.call_soon_threadsafe(task.cancel)
            thread.join()


def unix_sockets(table=UNIX_SOCKETS) -> list[str]:
    """-> the paths of the unix sockets open on this host. A network namespace does not close them: a folder that is mounted, also read-only, leads to them.
    LIMIT: a socket of another network namespace (a container) is not listed."""
    with open(table, encoding="utf-8", errors="surrogateescape") as lines:
        fields = [line.rstrip("\n").split(None, UNIX_PATH_FIELD) for line in lines]
    return sorted({f[UNIX_PATH_FIELD] for f in fields if len(f) > UNIX_PATH_FIELD and f[UNIX_PATH_FIELD].startswith(os.sep)})
