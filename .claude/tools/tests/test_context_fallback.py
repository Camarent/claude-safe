"""context_fallback: one headless Haiku session over the lp leads of a request; its usage is one metrics row (tag context-fallback); a session error returns "" (fake session, lp and metrics injected; temp dir)."""

import os
import shutil
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, context_fallback
from pipeline.ctx import Ctx
from pipeline.run import Run
from pipeline.util import read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp

FEATURE = "f"
GOAL = "Change `run_step` in src/app.py to retry."
FILL = "- src/app.py: run_step (retry loop)"


def _usage(result, error=""):
    """A claude.usage-shaped dict: every SUMS key present, cost set."""
    u: dict = dict.fromkeys(claude.SUMS, 0)
    u.update(cost_usd=0.02, result=result, error=error)
    return u


class ContextFallbackTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        os.makedirs(os.path.join(self.d, "src"))
        with open(os.path.join(self.d, "src", "app.py"), "w") as fh:
            fh.write("def run_step():\n    return 1\n")
        self.metrics = Ctx(Run(stage=FEATURE, dir=self.d)).metrics
        self.c = Ctx(Run(stage=FEATURE, dir=self.d))
        self.calls = []
        self.answer = _usage(FILL)
        self.error = None
        self.a = SimpleNamespace(feature=FEATURE, dir=self.d, session=self.fake_session)
        for p in (
            mock.patch("search.leadparts.outline_lines", return_value=["src/app.py: run_step@1"]),
            mock.patch("search.leadparts.symbol_lines", return_value=["- `run_step`: src/app.py:1"]),
        ):
            p.start()
            self.addCleanup(p.stop)

    def fake_session(self, args, cwd):
        """The injected session runner: records the call, answers with self.answer (or raises self.error)."""
        self.calls.append((args, cwd))
        if self.error is not None:
            raise self.error
        return self.answer

    def _fallback_rows(self):
        return [e for e in read_jsonl(self.metrics) if e.get("ev") == "session" and e.get("id") == context_fallback.CONTEXT_FALLBACK_TAG]

    def test_fill_text_and_one_metrics_row(self):
        out = context_fallback.context_fallback(self.a, self.c, self.d, GOAL)
        self.assertIn(FILL, out)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self._fallback_rows()), 1)

    def test_session_error_returns_empty_and_one_row(self):
        self.answer = _usage("", error="boom")
        out = context_fallback.context_fallback(self.a, self.c, self.d, GOAL)
        self.assertEqual(out, "")
        rows = self._fallback_rows()
        self.assertEqual(len(rows), 1)

    def test_session_raise_returns_empty(self):
        self.error = RuntimeError("session down")
        out = context_fallback.context_fallback(self.a, self.c, self.d, GOAL)
        self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
