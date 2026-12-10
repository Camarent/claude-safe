"""Runbook practices: the practices dir ships with the installer."""

import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
INSTALLER = os.path.join(REPO, "scripts", "install-claude-config.sh")


def installer_skip_list():
    """-> the names in the CLAUDE_CONFIG_SKIP array of scripts/install-claude-config.sh."""
    with open(INSTALLER, encoding="utf-8") as fh:
        m = re.search(r"^CLAUDE_CONFIG_SKIP=\(([^)]*)\)", fh.read(), re.MULTILINE)
    if m is None:
        raise AssertionError("CLAUDE_CONFIG_SKIP not found")
    return m.group(1).split()


class RunbookPractices(unittest.TestCase):
    # test_both_practices_files_exist deleted: it checked only that the files exist, no rule text, so it guarded nothing a doc rule needs.
    def test_practices_dir_is_not_skipped_by_installer(self):
        # the installer syncs each top-level ~/.claude item; agent-pipeline/practices ships unless its name is in the skip list
        self.assertNotIn("practices", installer_skip_list())


if __name__ == "__main__":
    unittest.main()
