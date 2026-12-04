"""is_research is defined in pipeline.steps_research and re-exported from pipeline.steps: both names are the same object, and steps_research does not import steps."""

import ast
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps, steps_research

_RESEARCH_SOURCE = steps_research.__file__


class ResearchImportTest(unittest.TestCase):
    def test_is_research_is_the_same_object_in_both_modules(self):
        self.assertIs(steps.is_research, steps_research.is_research)

    def test_next_research_is_the_same_object_in_both_modules(self):
        self.assertIs(steps._next_research, steps_research._next_research)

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
