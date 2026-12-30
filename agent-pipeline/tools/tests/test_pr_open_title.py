"""_open_pr: the stage PR is created with the planned pr-title (the squash title), never the `Stage: <name>` placeholder; a stage without a valid pr-title falls back to the chore(stage) goal title. Fake git and gh runners; no network, no real repo."""

import os
import sys
import tempfile
import unittest
import unittest.mock as mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_body, pr_ops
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
        self.open_prs = "[]"  # gh pr list reply: the open PRs of the branch
        self.diff_rc = 1  # git diff --quiet: 1 = the branch differs from the release branch
        self.cherry_out = "+abc\n"  # git cherry: a '+' line = a commit not in the release branch
        self.merge_tree = ("tree1\n", 1)  # git merge-tree --write-tree: (stdout, returncode)
        self.release_tree = "tree1"  # git rev-parse REL^{tree}

        def fake_run(argv, _repo):
            if argv[:3] == ["gh", "pr", "list"]:
                return _run_result(self.open_prs)
            if argv[:3] == ["gh", "pr", "create"]:
                self.created.append(argv)
                return _run_result("https://example.test/pr/1\n")
            raise AssertionError(f"unexpected command {argv}")

        def fake_git(_repo, *args):
            if args[:2] == ("rev-parse", "--verify"):
                return _run_result("", returncode=1)  # no origin ref: base is the local release branch
            if args[:2] == ("rev-list", "--count"):
                return _run_result("2\n")
            if args[:1] == ("diff",):
                return _run_result("", returncode=self.diff_rc)
            if args[:1] == ("cherry",):
                return _run_result(self.cherry_out)
            if args[:1] == ("merge-tree",):
                return _run_result(self.merge_tree[0], returncode=self.merge_tree[1])
            if args[:1] == ("rev-parse",) and args[-1].endswith("^{tree}"):
                return _run_result(f"{self.release_tree}\n")
            raise AssertionError(f"unexpected git {args}")

        patchers = (
            mock.patch.object(pr_base, "run", side_effect=fake_run),
            mock.patch.object(pr_base, "git", side_effect=fake_git),
            mock.patch.object(pr_ops, "release_branch", return_value="main"),
            mock.patch.object(pr_body, "build", return_value="body"),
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

    def test_branch_adding_no_content_opens_no_pr(self):
        self.diff_rc = 0  # the branch tree equals the release branch tree
        note = pr_ops._open_pr(self.a_dir, "/repo", None, PLAIN_STAGE, BRANCH)
        self.assertEqual(self.created, [])
        self.assertIn("adds nothing", note)

    def test_squashed_branch_after_release_moved_on_opens_no_pr(self):
        self.cherry_out = "+abc\n"  # the squash commit is not an ancestor of the release branch
        self.merge_tree = ("tree1\n", 0)  # a clean merge leaves the release tree unchanged
        note = pr_ops._open_pr(self.a_dir, "/repo", None, PLAIN_STAGE, BRANCH)
        self.assertEqual(self.created, [])
        self.assertIn("adds nothing", note)

    def test_branch_with_new_content_after_merge_still_gets_a_pr(self):
        self._write_tasks(PLAIN_STAGE, f"# Stage one\n\npr-title: {PLANNED}\ngoal: Do it.\n")
        self.merge_tree = ("tree2\n", 0)  # the clean merge changes the release tree: new content
        pr_ops._open_pr(self.a_dir, "/repo", None, PLAIN_STAGE, BRANCH)
        self.assertEqual(self._title_sent(), PLANNED)

    def test_existing_open_pr_is_reused_before_the_content_check(self):
        self.open_prs = '[{"number": 7, "url": "https://example.test/pr/7"}]'
        self.diff_rc = 0  # would say "adds nothing", but the open PR wins
        self.assertEqual(pr_ops._open_pr(self.a_dir, "/repo", None, PLAIN_STAGE, BRANCH), "PR #7 reused")
        self.assertEqual(self.created, [])


if __name__ == "__main__":
    unittest.main()
