"""The gh login refusal of the backlog loop: a wake that would start or resume a batch with a refusal opens nothing and sends one skip message; a hand run raises RunRefusedError; the wiring takes the batch token."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

import cs_backlog_loop
from pipeline import backlog_message
from pipeline.backlog_state import LoopState
from pipeline.backlog_wake import RunRefusedError, run_chosen, wake
from pipeline.configuration import BACKLOG_BATCH_PREFIX, BACKLOG_PHASE_PREPARED, WORK_DIR
from pipeline.configuration.backlog_loop import BACKLOG_GH_REFUSAL
from tests.backlog_test_fakes import (
    BATCH,
    FakeGit,
    FakePorts,
    _add,
    _land,
    _open_batch,
    _project,
    _settings,
    _store,
)

REFUSAL = "gh is not logged in (test refusal)"
FAKE_GH_TOKEN = "fake-gh-token-0123"  # a synthetic value, not a credential


def _folders(repo: Path) -> list[str]:
    """-> the batch folders under WORK_DIR; the loop state folder is not a batch."""
    work_root = repo / WORK_DIR
    return sorted(path.name for path in work_root.iterdir() if path.name.startswith(BACKLOG_BATCH_PREFIX)) if work_root.is_dir() else []


class GhRefusalWakeTest(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.repo = _project(self.tmp_path)
        self.store = _store(self.repo)
        self.ports = FakePorts()

    def test_start_with_refusal_opens_no_batch_and_sends_one_skip(self):
        _add(self.store, "a bug")

        wake(self.repo, self.ports.as_ports(), _settings(FakeGit(), gh_refusal=lambda: REFUSAL))

        self.assertEqual(_folders(self.repo), [])
        self.assertIsNone(LoopState(self.repo).load_batch())
        self.assertEqual((self.ports.commands, self.ports.sessions), ([], []))
        self.assertEqual(len(self.ports.sent), 1)
        self.assertIn(REFUSAL, self.ports.sent[0])

    def test_same_refusal_on_two_wakes_sends_one_message_then_login_starts_the_batch(self):
        _add(self.store, "a bug")
        refusal = [REFUSAL]
        self.ports.on_driver = lambda _cwd: _land(self.repo)

        wake(self.repo, self.ports.as_ports(), _settings(FakeGit(), gh_refusal=lambda: refusal[0]))
        wake(self.repo, self.ports.as_ports(), _settings(FakeGit(), gh_refusal=lambda: refusal[0]))
        self.assertEqual(len(self.ports.sent), 1)
        self.assertEqual(self.ports.commands, [])

        refusal[0] = ""
        wake(self.repo, self.ports.as_ports(), _settings(FakeGit(), gh_refusal=lambda: refusal[0]))

        self.assertTrue(any("started" in text for text in self.ports.sent))
        self.assertTrue(self.ports.commands)

    def test_resume_with_refusal_runs_nothing_and_keeps_the_batch_state(self):
        _add(self.store, "a bug")
        _open_batch(self.repo, self.store, BACKLOG_PHASE_PREPARED, resumes=0)
        before = LoopState(self.repo).load_batch()
        if before is None:
            self.fail("the open batch state was not saved")

        wake(self.repo, self.ports.as_ports(), _settings(FakeGit(), gh_refusal=lambda: REFUSAL))

        self.assertEqual(LoopState(self.repo).load_batch(), before)
        self.assertEqual(before.resumes, 0)
        self.assertEqual((self.ports.commands, self.ports.sessions), ([], []))
        self.assertEqual(len(self.ports.sent), 1)
        self.assertIn(REFUSAL, self.ports.sent[0])
        self.assertEqual(_folders(self.repo), [BATCH])

    def test_paused_project_and_no_open_entry_never_ask_gh(self):
        refusal = mock.Mock(return_value=REFUSAL)
        LoopState(self.repo).pause()
        _add(self.store, "a bug")

        wake(self.repo, self.ports.as_ports(), _settings(FakeGit(), gh_refusal=refusal))
        refusal.assert_not_called()

        LoopState(self.repo).resume()
        empty = _project(self.tmp_path / "empty")
        wake(empty, FakePorts().as_ports(), _settings(FakeGit(), gh_refusal=refusal))
        refusal.assert_not_called()

    def test_hand_run_with_refusal_raises_before_any_folder_or_state(self):
        entry_id = _add(self.store, "a bug")
        ports = FakePorts()

        with self.assertRaises(RunRefusedError) as caught:
            run_chosen(self.repo, [entry_id], ports.as_ports(), _settings(FakeGit(), gh_refusal=lambda: REFUSAL))

        self.assertEqual(str(caught.exception), REFUSAL)
        self.assertEqual(_folders(self.repo), [])
        self.assertIsNone(LoopState(self.repo).load_batch())
        self.assertEqual((ports.commands, ports.sent), ([], []))


class GhRefusalMessageTest(unittest.TestCase):
    def test_skip_message_keeps_the_remedy_sentence_of_the_real_refusal(self):
        text = backlog_message.skip_message("proj", BACKLOG_GH_REFUSAL, 1, "pause")

        self.assertIn(backlog_message.plain(BACKLOG_GH_REFUSAL), text)
        self.assertIn("GH_TOKEN", text)
        self.assertIn("secrets.env", text)


class GhRefusalWiringTest(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.tmp_path / "home"
        self.home.mkdir()
        # clear=True: an ambient GH_TOKEN (the developer's or CI's) never reaches the probe
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": os.environ.get("PATH", "")}, clear=True))
        self.repo = _project(self.tmp_path / "work")
        (self.repo / "pipeline.local.json").write_text(
            json.dumps({"branch_release": "main", "backlog_loop": {"sender": "none", "replans": 1, "retry_sessions": 2, "resume_max": 3}}),
            encoding="utf-8",
        )

    def test_real_ports_refusal_probes_gh_with_the_batch_token(self):
        secrets = self.home / ".config" / "secrets.env"
        secrets.parent.mkdir(parents=True, exist_ok=True)
        secrets.write_text(f"GH_TOKEN={FAKE_GH_TOKEN}\n", encoding="utf-8")
        _ports, settings = cs_backlog_loop.real_ports(self.repo)

        with mock.patch.object(cs_backlog_loop, "gh_login_refusal", return_value=REFUSAL) as probe:
            self.assertEqual(settings.gh_refusal(), REFUSAL)

        probe.assert_called_once_with(str(self.repo), {"GH_TOKEN": FAKE_GH_TOKEN})


if __name__ == "__main__":
    unittest.main()
