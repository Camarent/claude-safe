"""plan_rules.check_affected_tests: a non-test harness file (a page helper under a tests dir) that mentions a predicted module is no `tests-use:` user, so no warning asks to list it under `Affected tests:` (affected-entry refuses it there)."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_rules
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

HELPER = "tests/e2e/pages/login_page.py"
DECOY = "tests/test_decoy.py"


class TestsUseHelperTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        git(self.repo, "init", "-q", "-b", "main")
        self.put("src/engine.py", "x = 1\n")
        self.put(HELPER, "from src import engine\n")
        self.put(DECOY, "from src import engine\n")

    def put(self, rel, text):
        p = Path(self.repo, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        git(self.repo, "add", rel)

    def check(self, text):
        Path(self.d, "task-1.md").write_text(text, encoding="utf-8")
        return plan_rules.check_affected_tests(self.d, "task-1", self.repo)

    def test_page_helper_is_not_named_but_a_real_test_is(self):
        out = self.check("Predicted paths: src/engine.py\n")
        self.assertEqual(len(out), 1)
        self.assertIn(DECOY, out[0])
        self.assertNotIn("login_page", out[0])

    def test_helper_alone_gives_no_warning(self):
        git(self.repo, "rm", "-q", "-f", DECOY)
        self.assertEqual(self.check("Predicted paths: src/engine.py\n"), [])
