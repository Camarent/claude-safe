"""plan_context.phase_context with the local model down (STRATA=0 from the preflight): no explore call and no section digest call, the injected Haiku fill names the files and its heading says Haiku did it; no fill keeps the down line and writes no cache. Real STRATA env; the explore and section digests are mocks; temp dir, no claude-safe files."""

import io
import os
import shutil
import sys
import unittest
from contextlib import redirect_stderr
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import plan_context
from pipeline.configuration import LOCAL_MODEL_DOWN_MARKER, WORK_DIR
from search.ctx_config import CTX_DEFAULTS
from tests.support.tmpdirs import tracked_mkdtemp

FEATURE = "f"
PHASE_DIR = "phase-1"
PHASE = {"dir": PHASE_DIR, "goal": "Change `run_step` in src/app.py to retry.", "paths": ["src/app.py"], "done_when": "tests pass"}
FILL = "- src/app.py: run_step (Haiku: retry loop)"
UP_LINE = "- src/app.py: run_step (local model)"


class PhaseContextLocalDownTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()  # an empty repo: no claude-safe files
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.feature_dir = os.path.join(self.repo, WORK_DIR, FEATURE)
        os.makedirs(self.feature_dir)
        self.cache = os.path.join(self.feature_dir, "phases", PHASE_DIR, plan_context.PHASE_CACHE)
        env = mock.patch.dict(os.environ, {"STRATA": "0"})  # the preflight down signal
        env.start()
        self.addCleanup(env.stop)
        for p in (
            mock.patch.object(plan_context, "_phase_key", return_value={"goal": "g", "head": "h"}),
            mock.patch("pipeline.phase_context.ensure_index"),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.explore = mock.patch.object(plan_context, "_explore_digest", return_value=None).start()
        self.addCleanup(mock.patch.stopall)
        self.section = mock.patch.object(plan_context, "_model_digest", return_value=[UP_LINE]).start()

    def _build(self, fallback):
        return plan_context.phase_context(self.repo, self.feature_dir, PHASE, CTX_DEFAULTS, fallback)

    def test_down_makes_no_explore_or_section_call(self):
        fallback = mock.Mock(return_value=FILL)
        self._build(fallback)
        self.explore.assert_not_called()
        self.section.assert_not_called()
        fallback.assert_called_once()

    def test_down_stderr_has_no_explore_error(self):
        buf = io.StringIO()
        with redirect_stderr(buf):
            self._build(mock.Mock(return_value=FILL))
        self.assertNotIn("Connection refused", buf.getvalue())
        self.assertNotIn("explore", buf.getvalue())

    def test_haiku_fill_heading_says_haiku(self):
        out = self._build(mock.Mock(return_value=FILL))
        self.assertIn(FILL, out)
        self.assertIn("Haiku named", out)
        self.assertNotIn("files the local model names", out)

    def test_local_answer_keeps_local_heading(self):
        fallback = mock.Mock(return_value=FILL)
        with mock.patch.dict(os.environ, {"STRATA": "1"}), mock.patch.object(plan_context, "strata_up", return_value=True):
            out = self._build(fallback)
        self.assertIn(UP_LINE, out)
        self.assertIn("files the local model names", out)
        self.assertNotIn("Haiku named", out)
        fallback.assert_not_called()

    def test_no_fill_keeps_down_marker_and_no_cache(self):
        out = self._build(mock.Mock(return_value=""))
        self.assertIn(f"({LOCAL_MODEL_DOWN_MARKER}", out)
        self.assertFalse(os.path.exists(self.cache))

    def test_fill_is_cached(self):
        self._build(mock.Mock(return_value=FILL))
        self.assertTrue(os.path.exists(self.cache))


class NotesKeyMinCharsTest(unittest.TestCase):
    """A plan-notes line that names a 3-character phase name is kept by phase_context; a 2-character key selects nothing. The notes file is over NOTES_CAP, so the only way the tail line reaches the context is a key hit."""

    FILLER = "plain filler line\n" * 600  # > NOTES_CAP chars, names no phase key

    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.feature_dir = os.path.join(self.repo, WORK_DIR, FEATURE)
        os.makedirs(self.feature_dir)
        env = mock.patch.dict(os.environ, {"STRATA": "0"})
        env.start()
        self.addCleanup(env.stop)
        for p in (
            mock.patch.object(plan_context, "_phase_key", return_value={"goal": "g", "head": "h"}),
            mock.patch("pipeline.phase_context.ensure_index"),
            mock.patch.object(plan_context, "_explore_digest", return_value=None),
        ):
            p.start()
            self.addCleanup(p.stop)

    def _context_with_tail(self, dir_name, tail_line):
        with open(os.path.join(self.feature_dir, "plan-notes.md"), "w", encoding="utf-8") as fh:
            fh.write(self.FILLER + tail_line + "\n")
        phase = {"dir": dir_name, "goal": "g", "paths": [], "done_when": "tests pass"}
        return plan_context.phase_context(self.repo, self.feature_dir, phase, CTX_DEFAULTS, mock.Mock(return_value=""))

    def test_three_char_phase_name_keeps_its_notes_line(self):
        out = self._context_with_tail("01-abc", "abc note")
        self.assertIn("abc note", out)

    def test_two_char_phase_name_selects_no_notes_line(self):
        out = self._context_with_tail("01-ab", "ab note")
        self.assertNotIn("ab note", out)


if __name__ == "__main__":
    unittest.main()
