"""Client.settle quiet window, called directly (no patch) against the stdlib fake server in tests/support/fake_lsp.py."""

import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from search import lsp_client
from search.lsp_client import Client, uri
from tests.support.tmpdirs import tracked_mkdtemp

FAKE = str(Path(__file__).parent / "support" / "fake_lsp.py")
DEFAULT_QUIET_SECS = 2.0  # Client.settle default for quiet_secs
SETTLE_SECS = 10  # upper bound on the whole settle call; the fake publishes once, so settle ends on the quiet window


class SettleQuietTests(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        patcher = mock.patch.dict(lsp_client.SERVERS, {"py": ([sys.executable, "-I", FAKE], "python")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.c = Client("py", self.root)
        self.addCleanup(self._stop, self.c)
        self.f = os.path.join(self.root, "a.py")
        Path(self.f).write_text("one\n")

    @staticmethod
    def _stop(c):
        c.close()
        c.p.wait()
        assert c.p.poll() is not None

    def settle_elapsed(self, **kwargs):
        """Open the file (the fake publishes one diagnostic for it), then time one settle call on that target."""
        self.c.sync(self.f)
        start = time.time()
        found = self.c.settle(SETTLE_SECS, uri(self.f), **kwargs)
        return found, time.time() - start

    def test_custom_quiet_secs_ends_settle_early(self):
        found, elapsed = self.settle_elapsed(quiet_secs=0.1)
        self.assertTrue(found)
        self.assertLess(elapsed, DEFAULT_QUIET_SECS - 0.1)

    def test_default_quiet_secs_waits_full_window(self):
        found, elapsed = self.settle_elapsed()
        self.assertTrue(found)
        self.assertGreaterEqual(elapsed, DEFAULT_QUIET_SECS)
