"""A client and a far side for tests of the network filter (pipeline/net_filter.py): no name is looked up and no outside address is opened."""

import asyncio
import contextlib
import ssl

ALLOWED = "api.allowed.test"
# argv: the host:port of the CONNECT, the hex bytes to send through the tunnel. Prints the status code, then the hex bytes that come back.
CLIENT = """
import os, socket, sys
address = os.environ["HTTPS_PROXY"].rpartition("/")[2].split(":")
with socket.create_connection((address[0], int(address[1])), 10) as s:
    s.sendall(f"CONNECT {sys.argv[1]} HTTP/1.1\\r\\nHost: x\\r\\n\\r\\n".encode())
    answer = s.recv(4096)
    print(answer.split()[1].decode())
    if answer.split()[1] == b"200":
        data, back = bytes.fromhex(sys.argv[2]), b""
        s.sendall(data)
        while len(back) < len(data) and (more := s.recv(4096)):
            back += more
        print(back.hex())
"""


def hello(host) -> bytes:
    """-> the first bytes a real TLS client sends to HOST."""
    sent = ssl.MemoryBIO()
    client = ssl.create_default_context().wrap_bio(ssl.MemoryBIO(), sent, server_hostname=host)
    with contextlib.suppress(ssl.SSLWantReadError):  # it waits for the answer
        client.do_handshake()
    return sent.read()


class Far:
    """The far side of every tunnel: it sends back what it gets. asked: the (host, port) pairs the filter opened."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, int]] = []

    async def dial(self, host, port):
        self.asked.append((host, port))
        reader = asyncio.StreamReader()
        return reader, _Echo(reader)


class _Echo:
    def __init__(self, reader) -> None:
        self.reader = reader
        self.transport = self

    def write(self, data) -> None:
        self.reader.feed_data(data)

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        pass

    abort = close
