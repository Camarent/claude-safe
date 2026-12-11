"""The tuning settings of the stage are owned by configuration/tuning.py and importable from the pipeline.configuration facade."""

import fnmatch
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline.configuration import (
    DENIAL_LOG_NAME,
    ENV_ERROR_PATTERN,
    GATE_SKIP_PATHS,
    MERGE_RESIDUE_FILE,
    PGID_FILE_NAME,
)


class TuningSettings(unittest.TestCase):
    def test_env_error_pattern_matches_environment_failures_only(self):
        self.assertIsNotNone(re.search(ENV_ERROR_PATTERN, "bash: sox: command not found"))
        self.assertIsNotNone(re.search(ENV_ERROR_PATTERN, "ModuleNotFoundError: No module named 'x'"))
        self.assertIsNone(re.search(ENV_ERROR_PATTERN, "AssertionError: 3 != 4"))

    def test_gate_skip_paths_skip_markdown_only(self):
        self.assertTrue(any(fnmatch.fnmatch("docs/README.md", p) for p in GATE_SKIP_PATHS))
        self.assertFalse(any(fnmatch.fnmatch("src/main.py", p) for p in GATE_SKIP_PATHS))

    def test_file_names_are_plain_names(self):
        for name in (DENIAL_LOG_NAME, PGID_FILE_NAME, MERGE_RESIDUE_FILE):
            self.assertIsInstance(name, str)
            self.assertTrue(name)
            self.assertNotIn(os.sep, name)


if __name__ == "__main__":
    unittest.main()
