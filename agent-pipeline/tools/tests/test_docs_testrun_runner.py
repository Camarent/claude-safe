"""docs/modules/pipeline.md states that a bash -c Test line is never the runner of the changed-test check."""

import os
import sys
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS))
sys.path.insert(0, TESTS)
from repo_layout import repo_root

REPO = repo_root(__file__)
PIPELINE_DOC = os.path.join(REPO, "docs", "modules", "pipeline.md")
RUNNER_RULE = (
    "A `bash -c` Test line is never that runner: `_shell_argv` skips it. "
    "Otherwise the `affected_test_cmd` setting runs the files. "
    "With neither, the files are a named skip note, never a failure."
)


class ChangedTestRunnerDocTest(unittest.TestCase):
    def test_doc_states_bash_c_line_is_never_the_changed_test_runner(self):
        with open(PIPELINE_DOC, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn(RUNNER_RULE, text)


if __name__ == "__main__":
    unittest.main()
