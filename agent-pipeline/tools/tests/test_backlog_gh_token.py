"""The GH_TOKEN of the backlog loop: read from the secrets file and passed to every command and session of a batch, never into an argv or a log."""

import json
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cs_backlog_loop  # needs the sys.path insert above
from pipeline.backlog_send import read_secrets
from pipeline.backlog_timer import render_service
from tests.backlog_test_fakes import _project

FAKE_GH_TOKEN = "fake-gh-token-0123"  # a synthetic value, not a credential
TELEGRAM_TOKEN = "fake-telegram-token"  # a synthetic value, not a credential


class ReadSecretsGhTokenTest(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_gh_token_written_with_export_and_quotes_is_read(self):
        secrets = self.tmp_path / "secrets.env"
        secrets.write_text(f'export GH_TOKEN="{FAKE_GH_TOKEN}"\nTELEGRAM_BOT_TOKEN={TELEGRAM_TOKEN}\n', encoding="utf-8")

        found = read_secrets(secrets, ("GH_TOKEN",))

        self.assertEqual(found, {"GH_TOKEN": FAKE_GH_TOKEN})

    def test_default_keys_still_read_only_the_telegram_keys(self):
        secrets = self.tmp_path / "secrets.env"
        secrets.write_text(f"GH_TOKEN={FAKE_GH_TOKEN}\nTELEGRAM_BOT_TOKEN={TELEGRAM_TOKEN}\n", encoding="utf-8")

        self.assertEqual(read_secrets(secrets), {"TELEGRAM_BOT_TOKEN": TELEGRAM_TOKEN})


class LoopGhTokenTest(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.tmp_path / "home"
        self.home.mkdir()
        # clear=True: an ambient GH_TOKEN (the developer's or CI's) never reaches a test or a failure message
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(self.home), "PATH": os.environ.get("PATH", "")}, clear=True))
        self.repo = _project(self.tmp_path / "work")
        (self.repo / "pipeline.local.json").write_text(
            json.dumps({"branch_release": "main", "backlog_loop": {"sender": "none", "replans": 1, "retry_sessions": 2, "resume_max": 3}}),
            encoding="utf-8",
        )
        self.log = self.tmp_path / "command.log"

    def write_secrets(self, text: str) -> None:
        secrets = self.home / ".config" / "secrets.env"
        secrets.parent.mkdir(parents=True, exist_ok=True)
        secrets.write_text(text, encoding="utf-8")

    def test_command_env_gets_gh_token_when_env_is_none(self):
        self.write_secrets(f"GH_TOKEN={FAKE_GH_TOKEN}\n")
        ports, _settings = cs_backlog_loop.real_ports(self.repo)

        with mock.patch.object(cs_backlog_loop.subprocess, "run", autospec=True) as run:
            run.return_value.returncode = 0
            ports.command(["gh", "auth", "status"], self.repo, None, self.log)

        self.assertEqual(run.call_args.kwargs["env"], {**os.environ, "GH_TOKEN": FAKE_GH_TOKEN})

    def test_command_env_gets_gh_token_added_to_the_given_env(self):
        self.write_secrets(f"GH_TOKEN={FAKE_GH_TOKEN}\n")
        ports, _settings = cs_backlog_loop.real_ports(self.repo)

        with mock.patch.object(cs_backlog_loop.subprocess, "run", autospec=True) as run:
            run.return_value.returncode = 0
            ports.command(["git", "status"], self.repo, {"BACKLOG_PATH": "/x"}, self.log)

        self.assertEqual(run.call_args.kwargs["env"]["GH_TOKEN"], FAKE_GH_TOKEN)
        self.assertEqual(run.call_args.kwargs["env"]["BACKLOG_PATH"], "/x")

    def test_session_env_gets_gh_token(self):
        self.write_secrets(f"GH_TOKEN={FAKE_GH_TOKEN}\n")
        ports, _settings = cs_backlog_loop.real_ports(self.repo)

        with mock.patch.object(cs_backlog_loop.session_mod, "session", autospec=True, return_value={}) as session:
            ports.session("prompt", self.repo, {"BACKLOG_PATH": "/x"})

        self.assertEqual(session.call_args.kwargs["env_extra"], {"GH_TOKEN": FAKE_GH_TOKEN, "BACKLOG_PATH": "/x"})

    def test_token_is_in_no_argv_and_no_command_log(self):
        self.write_secrets(f"GH_TOKEN={FAKE_GH_TOKEN}\n")
        ports, _settings = cs_backlog_loop.real_ports(self.repo)

        with mock.patch.object(cs_backlog_loop.subprocess, "run", autospec=True) as run:
            run.return_value.returncode = 0
            with self.assertNoLogs(level=logging.DEBUG):  # no log record at all, so none carries the token
                ports.command(["gh", "auth", "status"], self.repo, None, self.log)

        self.assertNotIn(FAKE_GH_TOKEN, run.call_args.args[0])
        self.assertNotIn(FAKE_GH_TOKEN, self.log.read_text(encoding="utf-8") if self.log.exists() else "")

    def test_timer_service_text_holds_no_token(self):
        self.write_secrets(f"GH_TOKEN={FAKE_GH_TOKEN}\n")

        text = render_service(Path(cs_backlog_loop.__file__), [self.repo], os.environ.get("PATH", ""))

        self.assertNotIn(FAKE_GH_TOKEN, text)

    def test_empty_gh_token_keeps_the_ambient_token(self):
        self.write_secrets("GH_TOKEN=\n")
        os.environ["GH_TOKEN"] = "ambient-gh-token"  # patch.dict in setUp restores the environment
        ports, _settings = cs_backlog_loop.real_ports(self.repo)

        with mock.patch.object(cs_backlog_loop.subprocess, "run", autospec=True) as run:
            run.return_value.returncode = 0
            ports.command(["gh", "auth", "status"], self.repo, None, self.log)

        self.assertIsNone(run.call_args.kwargs["env"])

    def test_no_secrets_file_adds_nothing(self):
        ports, _settings = cs_backlog_loop.real_ports(self.repo)

        with mock.patch.object(cs_backlog_loop.subprocess, "run", autospec=True) as run:
            run.return_value.returncode = 0
            ports.command(["gh", "auth", "status"], self.repo, None, self.log)

        self.assertIsNone(run.call_args.kwargs["env"])

    def test_secrets_file_without_gh_token_adds_nothing(self):
        self.write_secrets(f"TELEGRAM_BOT_TOKEN={TELEGRAM_TOKEN}\n")
        ports, _settings = cs_backlog_loop.real_ports(self.repo)

        with mock.patch.object(cs_backlog_loop.subprocess, "run", autospec=True) as run:
            run.return_value.returncode = 0
            ports.command(["gh", "auth", "status"], self.repo, None, self.log)

        self.assertIsNone(run.call_args.kwargs["env"])


if __name__ == "__main__":
    unittest.main()
