"""plan_context.phase_context when the local model is down: the section digest's down lines hand the phase text to one metered Haiku session. A fill that answers is cached; a failed fill keeps the down line and writes no cache (fake session, injected builder; temp dir)."""

import os
import shutil
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import plan_context, plan_context_parts
from pipeline import claude, context_fallback, phase_context
from pipeline.configuration import WORK_DIR
from pipeline.ctx import Ctx
from pipeline.phase_context import HAIKU_FILL_LINE
from pipeline.run import Run
from pipeline.util import read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp

FEATURE = "f"
PHASE_DIR = "phase-1"
PHASE = {"dir": PHASE_DIR, "goal": "Change `run_step` in src/app.py to retry.", "paths": ["src/app.py"], "done_when": "tests pass"}
FILL = "- src/app.py: run_step (retry loop)"
SECTION = {"mode": "section"}  # no explore step: only the section digest, which is down here


def _usage(result, error=""):
    """A claude.usage-shaped dict: every SUMS key present, cost set."""
    u: dict = dict.fromkeys(claude.SUMS, 0)
    u.update(cost_usd=0.02, result=result, error=error)
    return u


def _builder(repo, _feature_dir, phase, cfg, digest):
    """Stands in for pipeline.phase_context.phase_context: calls the digest the way the real builder does."""
    return "\n".join(digest(repo, phase["goal"] + "\n" + " ".join(phase["paths"]), cfg)) + "\n"


class PhaseContextHaikuTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.feature_dir = os.path.join(self.d, WORK_DIR, FEATURE)
        self.cache = os.path.join(self.feature_dir, "phases", PHASE_DIR, plan_context.PHASE_CACHE)
        self.metrics = Ctx(Run(stage=FEATURE, dir=self.d)).metrics
        self.calls = []
        self.answer = _usage(FILL)
        self.error = None
        self.a = SimpleNamespace(feature=FEATURE, dir=self.d, session=self.fake_session)
        self.c = Ctx(Run(stage=FEATURE, dir=self.d, session=self.fake_session))
        for p in (
            mock.patch.object(phase_context, "phase_context", side_effect=_builder),
            mock.patch.object(plan_context, "_phase_key", return_value={"goal": "g", "head": "h"}),
            mock.patch.object(plan_context, "pick_roots", return_value=[self.d]),
            mock.patch.object(plan_context, "strata_up", return_value=True),  # the probe says up: the section digest runs and fails
            mock.patch.object(plan_context_parts, "model_files", side_effect=OSError("strata socket")),  # the section digest is down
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

    def _fallback(self, text):
        """The closure cli_feature passes: the Haiku fill over the phase text."""
        return context_fallback.context_fallback(self.a, self.c, self.d, text)

    def _build(self):
        return plan_context.phase_context(self.d, self.feature_dir, PHASE, SECTION, self._fallback)

    def test_down_fill_answers_text_and_caches_it(self):
        text = self._build()
        self.assertIn(FILL, text)
        self.assertEqual(text.splitlines()[0], HAIKU_FILL_LINE)  # the file digest says Haiku named the files
        self.assertNotIn(plan_context.DEGRADED_MARKERS[0], text)
        self.assertTrue(os.path.exists(self.cache))
        rows = [e for e in read_jsonl(self.metrics) if e.get("ev") == "session" and e.get("id") == context_fallback.CONTEXT_FALLBACK_TAG]
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(self.calls), 1)

    def test_failed_fill_keeps_down_line_and_writes_no_cache(self):
        self.error = RuntimeError("claude down")
        text = self._build()
        self.assertIn(plan_context.DEGRADED_MARKERS[0], text)
        self.assertNotIn(FILL, text)
        self.assertFalse(os.path.exists(self.cache))

    def test_local_model_up_skips_the_fill(self):
        with (
            mock.patch.object(plan_context, "strata_up", return_value=True),  # the probe says the model is up
            mock.patch.object(plan_context_parts, "model_files", return_value=["src/app.py"]),
            mock.patch.object(plan_context, "digest", return_value=["- src/app.py"]),
            mock.patch.object(plan_context, "with_tests", side_effect=lambda _r, n: n),
            mock.patch.object(plan_context, "with_docs", side_effect=lambda _r, n: n),
        ):
            text = self._build()
        self.assertNotIn(plan_context.DEGRADED_MARKERS[0], text)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
