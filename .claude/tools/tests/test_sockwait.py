"""connect_when_ready: waits for a Unix socket server to start listening."""

import os
import socket
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.sockwait import connect_when_ready


class ConnectWhenReadyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "srv.sock")

    def test_connects_to_server_that_listens_late(self):
        server = socket.socket(socket.AF_UNIX)
        self.addCleanup(server.close)

        def late_listen():
            server.bind(self.path)
            time.sleep(0.3)  # the server binds first and listens later: the connect must wait for listen()
            server.listen()

        thread = threading.Thread(target=late_listen)
        thread.start()
        self.addCleanup(thread.join)  # runs before server.close: the thread still uses the socket

        client = connect_when_ready(self.path, within=10)
        self.addCleanup(client.close)

        self.assertEqual(client.family, socket.AF_UNIX)

    def test_raises_when_nothing_listens(self):
        with self.assertRaises((ConnectionRefusedError, FileNotFoundError)):
            connect_when_ready(self.path, within=0.1)


if __name__ == "__main__":
    unittest.main()
