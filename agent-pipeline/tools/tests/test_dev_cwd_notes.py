"""dev-cwd constants: the guard env names and the MAIN-DIRT notes say the job worktree root is the dev's current directory."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import MAIN_DIRT_REWORK_NOTE, MAIN_WRITE_NOTE

# Deleted (assert-only, no call into the code under test, so they tested nothing):
# - GuardConstants.test_env_names_are_distinct_strings: compared the ENV_GUARD_* constants with each other.
# - test_log_file_and_tools: compared GUARD_LOG_FILE and GUARD_TOOLS with their own literals.
# - test_only_dev_roles_get_worktree_cwd: compared WORKTREE_CWD_AGENTS with its own literal tuple.


class NoteWording(unittest.TestCase):
    def test_write_note_names_current_directory(self):
        note = MAIN_WRITE_NOTE.format(files="f (mtime t, job start t)", more=0)
        self.assertIn("current directory", note)
        self.assertNotIn("relative paths only", note)

    def test_rework_note_names_current_directory(self):
        self.assertIn("current directory", MAIN_DIRT_REWORK_NOTE)
        self.assertNotIn("relative paths only", MAIN_DIRT_REWORK_NOTE)


if __name__ == "__main__":
    unittest.main()
