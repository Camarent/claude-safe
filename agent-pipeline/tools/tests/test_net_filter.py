"""net_filter: which tunnels the filter of a sandboxed session opens, and that nothing of it stays. The command runs on the host here; the tests of the
sandbox run it inside a network namespace."""

import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import net_filter
from tests.support.tunnel import ALLOWED, CLIENT, Far, hello


def with_extension(record, number, value) -> bytes:
    """-> the TLS hello RECORD with one more extension, every length corrected."""
    extra = number.to_bytes(2, "big") + len(value).to_bytes(2, "big") + value
    body, at = record[9:], 34
    for width in (1, 2, 1):
        at += width + int.from_bytes(body[at : at + width], "big")
    size = int.from_bytes(body[at : at + 2], "big") + len(extra)
    body = body[:at] + size.to_bytes(2, "big") + body[at + 2 :] + extra
    return record[:3] + (len(body) + 4).to_bytes(2, "big") + b"\x01" + len(body).to_bytes(3, "big") + body


class FilterTest(unittest.TestCase):
    def setUp(self):
        self.far = Far()

    def ask(self, target, data=b"", hosts=(ALLOWED,)) -> list[str]:
        """-> the lines CLIENT prints: the status, then what came back."""
        with net_filter.filtered(hosts, dial=self.far.dial) as net:
            argv = [*net.words, sys.executable, "-I", "-c", CLIENT, target, data.hex()]
            done = subprocess.run(argv, pass_fds=net.fds, capture_output=True, text=True, timeout=60, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_a_tunnel_to_the_allowed_host_carries_the_bytes_both_ways(self):
        data = hello(ALLOWED) + b"rest"
        self.assertEqual(self.ask(f"{ALLOWED}:443", data), ["200", data.hex()])
        self.assertEqual(self.far.asked, [(ALLOWED, 443)])

    def test_another_name_address_or_port_is_refused_before_it_is_looked_up(self):
        for target in (
            "other.test:443",
            f"{ALLOWED}:80",
            f"{ALLOWED}.other.test:443",
            f"secret.{ALLOWED}:443",
            f"{ALLOWED}@other.test:443",
            f"{ALLOWED}.:443",
            "127.0.0.1:443",
            "[::1]:443",
            "",
        ):
            with self.subTest(target):
                self.assertEqual(self.ask(target), ["403"])
        self.assertEqual(self.far.asked, [])

    def test_without_hosts_nothing_is_reached(self):
        self.assertEqual(self.ask(f"{ALLOWED}:443", hosts=()), ["403"])

    def test_a_tunnel_whose_tls_hello_does_not_name_the_host_alone_is_closed(self):
        """The address of the host can belong to a front server that serves any site the hello names."""
        good = hello(ALLOWED)
        second = b"\x00" + len(b"other.test").to_bytes(2, "big") + b"other.test"
        for why, data in {
            "another name": hello("other.test"),
            "no name": hello("127.0.0.1"),
            "two names": with_extension(good, net_filter.SERVER_NAME, len(second).to_bytes(2, "big") + second),
            "encrypted hello": with_extension(good, net_filter.ENCRYPTED_HELLO, b"x"),
            "no TLS": b"GET / HTTP/1.1\r\nHost: other.test\r\n\r\n",
            "another message": good[:5] + b"\x02" + good[6:],
            "cut": good[:3] + (20).to_bytes(2, "big") + good[5:25],
        }.items():
            with self.subTest(why):
                self.assertEqual(self.ask(f"{ALLOWED}:443", data), ["200", ""])

    def test_an_extra_extension_alone_is_no_reason_to_close(self):
        data = with_extension(hello(ALLOWED), 0xFFAA, b"x")
        self.assertEqual(self.ask(f"{ALLOWED}:443", data), ["200", data.hex()])

    def test_a_host_that_cannot_be_opened_is_a_bad_gateway(self):
        async def dial(_host, _port):
            raise OSError("no route")

        self.far.dial = dial
        self.assertEqual(self.ask(f"{ALLOWED}:443"), ["502"])

    def test_the_command_gets_the_variables_it_was_given(self):
        code = "import os; print(os.environ['ANY_PROXY'])"
        with net_filter.filtered((), (("ANY_PROXY", "{proxy}/x"),)) as net:
            done = subprocess.run([*net.words, sys.executable, "-c", code], pass_fds=net.fds, capture_output=True, text=True, timeout=60, check=True)
        self.assertRegex(done.stdout, r"^http://127\.0\.0\.1:\d+/x$")


class EndTest(unittest.TestCase):
    """The thread and the descriptors of the filter go on every way out."""

    def left(self):
        return [t for t in threading.enumerate() if t.name == "net-filter"], len(os.listdir("/proc/self/fd"))

    def test_nothing_stays_after_any_end(self):
        def no_start(_net):
            pass

        def failed(_net):
            raise ValueError

        def killed_with_an_open_tunnel(net):
            code = f"{CLIENT}\nimport time\ns2 = socket.create_connection((address[0], int(address[1])))\nprint('open', flush=True)\ntime.sleep(60)"
            argv = [*net.words, sys.executable, "-I", "-c", code, f"{ALLOWED}:443", hello(ALLOWED).hex()]
            with subprocess.Popen(argv, pass_fds=net.fds, stdout=subprocess.PIPE, text=True) as process:
                assert process.stdout is not None
                lines = [process.stdout.readline() for _ in range(3)]
                process.kill()
            self.assertEqual((lines[0], lines[2]), ("200\n", "open\n"))

        before = self.left()
        for end in (no_start, failed, *[killed_with_an_open_tunnel] * 10):  # where the last connection stands when the end comes differs
            with self.subTest(end.__name__):
                try:
                    with net_filter.filtered((ALLOWED,), dial=Far().dial) as net:
                        end(net)
                except ValueError:
                    pass
                self.assertEqual(self.left(), before)


class UnixSocketsTest(unittest.TestCase):
    def test_an_open_socket_file_is_listed_and_an_abstract_one_is_not(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as folder, socket.socket(socket.AF_UNIX) as named, socket.socket(socket.AF_UNIX) as abstract:
            path = os.path.join(folder, "a b")
            named.bind(path)
            abstract.bind(f"\0{path}")
            self.assertEqual([p for p in net_filter.unix_sockets() if folder in p], [path])


if __name__ == "__main__":
    unittest.main()
