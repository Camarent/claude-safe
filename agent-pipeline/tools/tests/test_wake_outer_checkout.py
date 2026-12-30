"""A wake on a plain folder inside a git checkout is refused, so the queue of the outer checkout stays as it is. Everything runs in temp repos."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline.backlog_file import BacklogStore, outer_checkout
from pipeline.backlog_wake import RunRefusedError, run_chosen, wake
from pipeline.configuration import BACKLOG_NOTES_PATH, WORK_DIR
from tests.backlog_test_fakes import FakeGit, FakePorts, _settings


class OuterCheckoutTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.outer = Path(tmp.name).resolve() / "outer"
        self.plain = self.outer / "projects" / "plain"
        self.plain.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.outer)], check=True, capture_output=True)
        self.queue = self.outer / BACKLOG_NOTES_PATH
        self.queue.parent.mkdir()
        store = BacklogStore(self.queue, "outer")
        self.entry = store.add("bug", "a problem of the outer project", "fixed").id
        store.add_feature("a feature", "built", self._brief(), self.outer)

    def _brief(self) -> Path:
        brief = self.outer / "brief.md"
        brief.write_text("build it\n", encoding="utf-8")
        return brief

    def test_wake_on_a_plain_folder_is_refused_and_the_outer_queue_is_unchanged(self):
        before = self.queue.read_bytes()
        ports = FakePorts()
        for call in (
            lambda: wake(self.plain, ports.as_ports(), _settings(FakeGit())),
            lambda: run_chosen(self.plain, [self.entry], ports.as_ports(), _settings(FakeGit())),
        ):
            with self.assertRaisesRegex(RunRefusedError, "plain folder inside the git checkout"):
                call()
        self.assertEqual(self.queue.read_bytes(), before)
        self.assertEqual((ports.commands, ports.sessions, ports.sent), ([], [], []))
        self.assertFalse((self.plain / WORK_DIR).exists())

    def test_a_checkout_root_a_worktree_and_a_folder_in_no_checkout_are_no_plain_folder(self):
        for args in (["config", "user.email", "t@example.com"], ["config", "user.name", "t"], ["commit", "-q", "--allow-empty", "-m", "init"]):
            subprocess.run(["git", "-C", str(self.outer), *args], check=True, capture_output=True)
        inner = self.outer / "wt"
        subprocess.run(["git", "-C", str(self.outer), "worktree", "add", "-q", str(inner)], check=True, capture_output=True)
        self.assertEqual(outer_checkout(self.plain), self.outer)
        for folder in (self.outer, inner, self.outer.parent):
            with self.subTest(folder=folder.name):
                self.assertIsNone(outer_checkout(folder))


if __name__ == "__main__":
    unittest.main()
