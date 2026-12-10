"""Shorten the diagnostics quiet window of lsp_client.Client.settle for tests that run it against a fake server."""

import contextlib
from collections.abc import Generator
from unittest import mock

from search import lsp_client

FAST_QUIET_SECS = 0.1  # the production window is 2.0 s; the fake server sends one publish, so a short silence is enough


@contextlib.contextmanager
def short_settle(quiet_secs: float = FAST_QUIET_SECS) -> Generator[None, None, None]:
    """Inside the block every Client.settle call uses quiet_secs of silence; the patch is undone on exit."""
    real = lsp_client.Client.settle

    def settle(self, secs, target=None):
        return real(self, secs, target, quiet_secs=quiet_secs)

    with mock.patch.object(lsp_client.Client, "settle", settle):
        yield
