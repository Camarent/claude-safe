"""A home folder without a Vibe sign-in, for tests that start a stand-in for Vibe outside the sandbox: the pipeline refuses that beside a real sign-in."""

import os
import unittest
from unittest import mock

from tests.support.tmpdirs import tracked_mkdtemp


def without_sign_in(case: unittest.TestCase) -> str:
    """Give CASE an empty home folder until it ends -> its path."""
    home = tracked_mkdtemp(prefix="home-")
    env = mock.patch.dict(os.environ, {"HOME": home})
    env.start()
    case.addCleanup(env.stop)
    return home
