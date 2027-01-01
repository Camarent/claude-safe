"""The answer pack of the code search is in the plan context whether or not the local model gives an answer. Cases: off (STRATA=0), offline (no answer), silent (an answer with no file) and failing (the call raises), for the initial plan (goal text, plan_run.code_context) and the phase plan (plan_context.phase_context). Test doubles only: the local model and lp are mocks; temp dir, no real model."""

import os
import shutil
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import plan_context, plan_context_parts
from pipeline import plan_run
from pipeline.configuration import LOCAL_MODEL_DOWN_MARKER, PLAN_CONTEXT_FILE, WORK_DIR
from search.ctx_config import CTX_DEFAULTS
from tests.support.tmpdirs import tracked_mkdtemp

FEATURE = "f"
GOAL = "Change `run_step` in src/app.py to retry."
PHASE_DIR = "phase-1"
PHASE = {"dir": PHASE_DIR, "goal": GOAL, "paths": ["src/app.py"], "done_when": "tests pass"}
FILL = "- src/app.py: run_step (found)"
NAMED_LINE = "- src/app.py: run_step (local model)"
MARK = f"({LOCAL_MODEL_DOWN_MARKER}"


class _Base(unittest.TestCase):
    def start(self, patcher):
        """Start PATCHER and undo it at the end of the test, even when the test fails."""
        made = patcher.start()
        self.addCleanup(patcher.stop)
        return made

    def make_repo(self, root):
        os.makedirs(os.path.join(root, "src"))
        with open(os.path.join(root, "src", "app.py"), "w", encoding="utf-8") as fh:
            fh.write("def run_step():\n    return 1\n")


class InitialPlanSilentTest(_Base):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.make_repo(self.d)
        self.nested = os.path.join(self.d, "nested")
        self.make_repo(self.nested)
        self.out = os.path.join(self.d, WORK_DIR, FEATURE, PLAN_CONTEXT_FILE)
        self.a = SimpleNamespace(feature=FEATURE, dir=self.d, session=None)
        self.env = self.start(mock.patch.dict(os.environ, {"STRATA": "1"}))
        self.search = self.start(mock.patch("pipeline.code_pack.pack_section", return_value=[FILL]))
        self.start(mock.patch.object(plan_run, "repo_dir", return_value=self.d))
        self.start(mock.patch.object(plan_run, "project", return_value="proj"))
        self.start(mock.patch("search.ctx_config.ctx_config", return_value={}))
        self.start(mock.patch("search.ctx_config.ensure_index"))
        self.start(mock.patch.object(plan_context, "seed_leads", return_value=""))
        self.pick = self.start(mock.patch.object(plan_context, "pick_roots", return_value=[self.d]))
        self.model_files = self.start(mock.patch.object(plan_context_parts, "model_files", return_value=[]))
        self.digest = self.start(mock.patch.object(plan_context, "digest", return_value=[]))
        self.start(mock.patch.object(plan_context, "with_tests", side_effect=lambda root, files: list(files)))
        self.start(mock.patch.object(plan_context, "with_docs", side_effect=lambda root, files: list(files)))
        self.start(mock.patch.object(plan_context, "outline_lines", return_value=[]))
        self.explore = self.start(mock.patch("localmodel.explore.explore", return_value=None))

    def _run(self):
        """-> the text of plan-context.md after the planner's context step."""
        self.assertIn("plan-context.md", plan_run.code_context(self.a, GOAL))
        with open(self.out, encoding="utf-8") as fh:
            return fh.read()

    def _goal_text(self):
        return plan_context.goal_context(self.d, GOAL, CTX_DEFAULTS)

    def test_off_asks_no_model(self):
        os.environ["STRATA"] = "0"
        text = self._run()
        self.explore.assert_not_called()
        self.model_files.assert_not_called()
        self.assertIn(FILL, text)
        self.assertNotIn(MARK, text)

    def test_offline_keeps_the_pack_and_says_so(self):
        text = self._run()
        self.explore.assert_called_once()
        self.assertIn(FILL, text)
        self.assertIn(MARK, text)

    def test_failing_model_keeps_the_pack_and_says_so(self):
        self.explore.side_effect = RuntimeError("strata socket")
        with mock.patch.object(plan_context, "swallowed") as logged:
            text = self._run()
        logged.assert_called_once()
        self.assertIn(FILL, text)
        self.assertIn(MARK, text)

    def test_every_picked_repo_has_its_pack(self):
        self.pick.return_value = [self.d, self.nested]
        self.model_files.side_effect = lambda root, text, cfg: ["src/app.py"] if root == self.d else []
        self.digest.return_value = [NAMED_LINE]
        text = self._goal_text()
        self.assertEqual([c.args[0] for c in self.search.call_args_list], [self.d, self.nested])
        self.assertIn(NAMED_LINE, text)
        self.assertNotIn(MARK, text)

    def test_no_pack_is_said(self):
        os.environ["STRATA"] = "0"
        self.search.return_value = []
        self.assertIn("(`lp find` gave nothing for ", self._goal_text())


class PhaseSilentTest(_Base):
    def setUp(self):
        self.repo = tracked_mkdtemp()  # an empty repo: no claude-safe files
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.feature_dir = os.path.join(self.repo, WORK_DIR, FEATURE)
        os.makedirs(self.feature_dir)
        self.search = self.start(mock.patch.object(plan_context, "pack_section", return_value=[FILL]))
        self.start(mock.patch.object(plan_context, "_phase_key", return_value={"goal": "g", "head": "h"}))
        self.start(mock.patch("pipeline.phase_context.ensure_index"))
        self.start(mock.patch.object(plan_context, "pick_roots", return_value=[self.repo]))
        self.strata_up = self.start(mock.patch.object(plan_context, "strata_up", return_value=True))
        self.model_files = self.start(mock.patch.object(plan_context_parts, "model_files", return_value=[]))
        self.start(mock.patch.object(plan_context, "digest", return_value=[]))
        self.start(mock.patch.object(plan_context, "with_tests", side_effect=lambda root, files: list(files)))
        self.start(mock.patch.object(plan_context, "with_docs", side_effect=lambda root, files: list(files)))
        self.start(mock.patch.object(plan_context, "outline_lines", return_value=[]))
        self.explore = self.start(mock.patch("localmodel.explore.explore", return_value=None))
        self.swallowed = self.start(mock.patch.object(plan_context, "swallowed"))
        self.start(mock.patch.dict(os.environ, {"STRATA": "1"}))

    def _build(self):
        return plan_context.phase_context(self.repo, self.feature_dir, PHASE, CTX_DEFAULTS)

    def test_off_uses_the_pack_without_explore_or_section(self):
        self.strata_up.return_value = False
        text = self._build()
        self.explore.assert_not_called()
        self.model_files.assert_not_called()
        self.search.assert_called_once()
        self.assertIn(FILL, text)

    def test_offline_uses_the_pack(self):
        text = self._build()
        self.explore.assert_called_once()
        self.search.assert_called_once()
        self.assertIn(FILL, text)

    def test_silent_explorer_runs_section_then_the_pack(self):
        self.explore.return_value = []
        text = self._build()
        self.model_files.assert_called_once()
        self.search.assert_called_once()
        self.assertIn(FILL, text)

    def test_failing_explorer_is_logged_and_the_pack_is_used(self):
        self.explore.side_effect = RuntimeError("strata socket")
        text = self._build()
        self.swallowed.assert_called_once()
        self.assertEqual(self.swallowed.call_args[0][0], "plan_context.explore_digest")
        self.search.assert_called_once()
        self.assertIn(FILL, text)


if __name__ == "__main__":
    unittest.main()
