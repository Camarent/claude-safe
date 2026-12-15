"""_open_pr: the stage PR is created with the planned pr-title (the squash title), never the `Stage: <name>` placeholder; a stage without a valid pr-title falls back to the chore(stage) goal title. Fake git and gh runners; no network, no real repo."""

import os
import sys
import tempfile
import unittest
import unittest.mock as mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_ops
from pipeline.configuration.layout import TASKS_FILE, WORK_DIR

PLAIN_STAGE = "feat/one"
PHASE_STAGE = "feat/phases/02-b"
BRANCH = "job/one"
PLANNED = "feat(one): add the planned thing"


def _run_result(stdout="", returncode=0):
    return SimpleNamespace(stdout=stdout, stderr="", returncode=returncode)


class OpenPrTitle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.a_dir = tmp.name
        self.created: list[list[str]] = []

        def fake_run(argv, _repo):
            if argv[:3] == ["gh", "pr", "list"]:
                return _run_result("[]")
            if argv[:3] == ["gh", "pr", "create"]:
                self.created.append(argv)
                return _run_result("https://example.test/pr/1\n")
            raise AssertionError(f"unexpected command {argv}")

        def fake_git(_repo, *args):
            if args[:2] == ("rev-parse", "--verify"):
                return _run_result("", returncode=1)  # no origin ref: base is the local release branch
            if args[:2] == ("rev-list", "--count"):
                return _run_result("2\n")
            raise AssertionError(f"unexpected git {args}")

        patchers = (
            mock.patch.object(pr_ops.pr_base, "_run", side_effect=fake_run),
            mock.patch.object(pr_ops.pr_base, "_git", side_effect=fake_git),
            mock.patch.object(pr_ops, "release_branch", return_value="main"),
            mock.patch.object(pr_ops.pr_body, "build", return_value="body"),
        )
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _write_tasks(self, stage, text):
        path = os.path.join(self.a_dir, WORK_DIR, stage, TASKS_FILE)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def _title_sent(self):
        self.assertEqual(len(self.created), 1)
        argv = self.created[0]
        return argv[argv.index("--title") + 1]

    def test_plain_stage_sends_the_planned_pr_title(self):
        self._write_tasks(PLAIN_STAGE, f"# Stage one\n\npr-title: {PLANNED}\ngoal: Do it.\n")
        pr_ops._open_pr(self.a_dir, "/repo", None, PLAIN_STAGE, BRANCH)
        self.assertEqual(self._title_sent(), PLANNED)

    def test_phase_stage_sends_the_planned_pr_title_not_the_placeholder(self):
        self._write_tasks(PHASE_STAGE, f"# Phase two\n\npr-title: {PLANNED}\ngoal: Do it.\n")
        pr_ops._open_pr(self.a_dir, "/repo", None, PHASE_STAGE, BRANCH)
        title = self._title_sent()
        self.assertEqual(title, PLANNED)
        self.assertFalse(title.startswith("Stage: "))

    def test_missing_pr_title_falls_back_to_the_chore_goal_title(self):
        self._write_tasks(PLAIN_STAGE, "# Stage one\n\npr-title: not a conventional title\ngoal: Make the thing work.\n")
        pr_ops._open_pr(self.a_dir, "/repo", None, PLAIN_STAGE, BRANCH)
        title = self._title_sent()
        self.assertTrue(title.startswith("chore(one): "), title)
        self.assertIn("make the thing work", title)


if __name__ == "__main__":
    unittest.main()
