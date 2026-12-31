"""codesrv idle exit with a short CODESRV_IDLE: the accept poll follows the idle limit, and the server loop returns within that window (socket and signal state restored)."""

import atexit
import importlib
import os
import shutil
import signal
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SHORT_IDLE_S = 1
SLACK_S = 10  # generous bound for loaded hosts; the exit itself takes about two accept polls


def _fresh_codesrv(env):
    """Import search.codesrv anew under env (its IDLE and SOCK are read at import); the caller restores sys.modules."""
    sys.modules.pop("search.codesrv", None)
    with mock.patch.dict(os.environ, env):
        return importlib.import_module("search.codesrv")


class CodesrvIdleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.sock = os.path.join(tmp, "codesrv.sock")
        saved_module = sys.modules.get("search.codesrv")
        self.addCleanup(self._restore_module, saved_module)
        saved_signals = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
        for sig, handler in saved_signals.items():
            self.addCleanup(signal.signal, sig, handler)
        self.env = {"CODESRV_IDLE": str(SHORT_IDLE_S), "CODESRV_SOCK": self.sock}

    def _restore_module(self, saved_module):
        if saved_module is None:
            sys.modules.pop("search.codesrv", None)
        else:
            sys.modules["search.codesrv"] = saved_module

    def test_accept_poll_follows_short_idle(self):
        codesrv = _fresh_codesrv(self.env)
        self.addCleanup(atexit.unregister, codesrv.close_pool)
        self.assertEqual(codesrv.IDLE, SHORT_IDLE_S)
        self.assertLessEqual(codesrv.ACCEPT_POLL_S, max(SHORT_IDLE_S, 0.1))

    def test_server_exits_within_poll_window(self):
        codesrv = _fresh_codesrv(self.env)
        self.addCleanup(atexit.unregister, codesrv.close_pool)
        saved_stdio = (sys.stdout, sys.stderr)
        self.addCleanup(setattr, sys, "stdout", saved_stdio[0])
        self.addCleanup(setattr, sys, "stderr", saved_stdio[1])
        window_s = codesrv.IDLE + 2 * codesrv.ACCEPT_POLL_S
        started = time.monotonic()
        with mock.patch.dict(os.environ, self.env):
            codesrv.main()  # no client connects: the idle check must end the loop
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, window_s + SLACK_S)
        self.assertFalse(os.path.exists(self.sock))

    def test_server_that_holds_too_much_ends_between_requests(self):
        codesrv = _fresh_codesrv(self.env)
        self.addCleanup(atexit.unregister, codesrv.close_pool)
        with mock.patch.object(codesrv, "used_mb", return_value=codesrv.CODESRV_MAX_MB + 1):
            self.assertTrue(codesrv.too_big())
            busy = threading.Event()
            t = threading.Thread(target=busy.wait, args=(30,), daemon=True)
            t.start()
            codesrv.ACTIVE.add(t)
            self.assertFalse(codesrv.too_big())
            busy.set()
            t.join(30)
            self.assertTrue(codesrv.too_big())
        self.assertFalse(codesrv.too_big())


if __name__ == "__main__":
    unittest.main()
