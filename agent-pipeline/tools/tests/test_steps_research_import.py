"""is_research is defined in pipeline.steps_research and re-exported from pipeline.steps: both names are the same object, and steps_research does not import steps."""

import ast
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps_research
from pipeline.configuration import DONE, EV_REPORT, EV_SKIP, SKIPPED
from tests.support.tmpdirs import tracked_mkdtemp

_RESEARCH_SOURCE = steps_research.__file__


class ResearchImportTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        os.makedirs(os.path.join(self.root, ".work", "s"))

    def write_task(self, tid, header):
        with open(os.path.join(self.root, ".work", "s", tid + ".md"), "w", encoding="utf-8") as fh:
            fh.write(header)

    def test_steps_is_research_answers_from_the_task_file(self):
        # called through the steps re-export: the task file header decides
        self.write_task("task-1", "Type: research\n")
        self.write_task("task-2", "Type: dev\n")
        a = SimpleNamespace(dir=self.root, stage="s")
        self.assertTrue(steps_research.is_research(a, {"id": "task-1"}))
        self.assertFalse(steps_research.is_research(a, {"id": "task-2"}))

    def test_next_research_through_steps_stops_after_a_done_step(self):
        # the re-exported next_research: a finished step with no follow-up returns None (no dispatch, no ask)
        a = SimpleNamespace(dir=self.root, stage="s")
        mine = [{"ev": EV_REPORT, "id": "dev-1", "role": "dev", "verdict": DONE}]
        self.assertIsNone(steps_research.next_research(a, {"id": "task-1"}, mine, "rid", None, None))

    def test_next_research_through_steps_is_quiet_after_a_skip(self):
        a = SimpleNamespace(dir=self.root, stage="s")
        mine = [{"ev": EV_SKIP, "id": "skip-1", "role": "lead", "verdict": SKIPPED}]
        self.assertIsNone(steps_research.next_research(a, {"id": "task-1"}, mine, "rid", None, None))

    def test_steps_research_does_not_import_steps(self):
        # Parse the source: a `from .steps import x` binds no `steps` name, so an
        # attribute check cannot see it. Any import whose module is steps fails.
        with open(_RESEARCH_SOURCE, encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=_RESEARCH_SOURCE)
        offending = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""] + [alias.name for alias in node.names]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            if any(name.split(".")[-1] == "steps" for name in names):
                offending.append(node.lineno)
        self.assertEqual(offending, [])


if __name__ == "__main__":
    unittest.main()
