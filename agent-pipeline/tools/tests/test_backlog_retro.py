"""The backlog-loop retro: numbers by the command port, one session only when a signal trips, no second session, failures returned as reasons."""

import os
import subprocess
import sys
import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import backlog_retro
from pipeline.backlog_file import Entry, render_line
from pipeline.configuration import BACKLOG_NOTES_PATH, ENV_PIPELINE_PROJECT, backlog_loop
from retro.retro_numbers import render
from tests.support.tmpdirs import tracked_mkdtemp

TRIPPED_SIGNAL = "gate-red"
QUIET_TEXT = render([], [], 0)
TRIPPED_TEXT = render([(TRIPPED_SIGNAL, "the gate stayed red")], [], 0)
ANSWERED = "gate-red: the lint config is missing. task L3 in the project\ntop-cost: a hook hangs. task L9 in the pipeline project\nstuck: a night. no task: the owner slept\n"
NUMBERS_COMMAND = ["retro-numbers", "--out"]


def numbers_path(batch_dir: Path) -> Path:
    folder = batch_dir / backlog_loop.BACKLOG_RETRO_DIR
    folder.mkdir(parents=True, exist_ok=True)
    return folder / backlog_loop.BACKLOG_RETRO_NUMBERS_FILE


def write_numbers(batch_dir: Path, text: str) -> None:
    numbers_path(batch_dir).write_text(text + "\n", encoding="utf-8")


class Recorder:
    """A fake session: records each prompt, writes TEXT to the CAUSES file when given and returns the reason it was given."""

    def __init__(self, reason: str | None = None, causes: Path | None = None, text: str = ANSWERED) -> None:
        self.prompts: list[str] = []
        self.reason = reason
        self.causes = causes
        self.text = text

    def __call__(self, prompt: str) -> str | None:
        self.prompts.append(prompt)
        if self.causes is not None:
            self.causes.parent.mkdir(parents=True, exist_ok=True)
            self.causes.write_text(self.text, encoding="utf-8")
        return self.reason


class FakeCommand:
    """A fake command port: records each call, appends OUTPUT to the log, writes NUMBERS into the batch folder when given, returns CODE or raises ERROR."""

    def __init__(self, numbers: str | None = None, code: int = 0, output: str = "", error: OSError | None = None) -> None:
        self.calls: list[tuple[list[str], Path, Mapping[str, str] | None, Path]] = []
        self.numbers = numbers
        self.code = code
        self.output = output
        self.error = error

    def __call__(self, args: Sequence[str], cwd: Path, env: Mapping[str, str] | None, log_path: Path) -> int:
        self.calls.append((list(args), cwd, env, log_path))
        if self.error is not None:
            raise self.error
        with log_path.open("a", encoding="utf-8") as log:
            log.write(self.output)
        if self.numbers is not None:
            numbers_path(cwd).write_text(self.numbers + "\n", encoding="utf-8")
        return self.code


class BacklogRetroTest(unittest.TestCase):
    def setUp(self) -> None:
        self.batch = Path(tracked_mkdtemp())
        self.causes = self.batch / backlog_loop.BACKLOG_RETRO_DIR / backlog_loop.BACKLOG_RETRO_CAUSES_FILE
        pipeline = Path(tracked_mkdtemp())
        for repo, entry_id in ((self.batch, "L3"), (pipeline, "L9")):
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            (repo / BACKLOG_NOTES_PATH).parent.mkdir()
            entry = Entry(id=entry_id, kind="bug", date="2026-12-01", problem="p", done="d", src=(), origin="p")
            (repo / BACKLOG_NOTES_PATH).write_text(render_line(entry) + "\n", encoding="utf-8")
        self.enterContext(mock.patch.dict(os.environ, {ENV_PIPELINE_PROJECT: str(pipeline)}))

    def test_tripped_file_starts_one_session_naming_numbers_and_causes(self) -> None:
        write_numbers(self.batch, TRIPPED_TEXT)
        session = Recorder(causes=self.causes)
        command = FakeCommand()
        self.assertIsNone(backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, session, command))
        self.assertEqual(command.calls, [])
        self.assertEqual(len(session.prompts), 1)
        prompt = session.prompts[0]
        self.assertIn(str(numbers_path(self.batch)), prompt)
        self.assertIn(str(self.batch / backlog_loop.BACKLOG_RETRO_DIR / backlog_loop.BACKLOG_RETRO_CAUSES_FILE), prompt)
        for part in ("cs-backlog add", "cs-backlog seen", "--pipeline", "Fix nothing", "One root cause is one task", "no project name"):
            self.assertIn(part, prompt)

    def test_a_cause_with_no_task_and_no_reason_or_no_causes_file_is_named(self) -> None:
        write_numbers(self.batch, TRIPPED_TEXT)
        session = Recorder(causes=self.causes, text=ANSWERED + "explore: agents grep too much\n")
        reason = backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, session, FakeCommand())
        self.assertEqual(reason, "retro causes with no known task and no reason: explore: agents grep too much")
        self.causes.unlink()
        invented = Recorder(causes=self.causes, text="stuck: a hang. task L8 in the pipeline project\n")
        self.assertIn("task L8", backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, invented, FakeCommand()) or "")
        self.causes.unlink()
        self.assertEqual(backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, Recorder(), FakeCommand()), "retro session wrote no causes")

    def test_quiet_file_starts_no_session(self) -> None:
        write_numbers(self.batch, QUIET_TEXT)
        session = Recorder()
        self.assertIsNone(backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, session, FakeCommand()))
        self.assertEqual(session.prompts, [])

    def test_existing_causes_file_starts_no_second_session(self) -> None:
        write_numbers(self.batch, TRIPPED_TEXT)
        causes = self.batch / backlog_loop.BACKLOG_RETRO_DIR / backlog_loop.BACKLOG_RETRO_CAUSES_FILE
        causes.write_text("gate-red: the fixer changed nothing\n", encoding="utf-8")
        session = Recorder()
        self.assertIsNone(backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, session, FakeCommand()))
        self.assertEqual(session.prompts, [])

    def test_missing_numbers_file_runs_the_numbers_command_through_the_port_with_a_log(self) -> None:
        command = FakeCommand(numbers=TRIPPED_TEXT)
        session = Recorder(causes=self.causes)
        self.assertIsNone(backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, session, command))
        folder = self.batch / backlog_loop.BACKLOG_RETRO_DIR
        self.assertEqual(command.calls, [(NUMBERS_COMMAND, self.batch, None, folder / backlog_loop.BACKLOG_RETRO_NUMBERS_LOG)])
        self.assertEqual(len(session.prompts), 1)

    def test_failed_numbers_command_returns_reason_from_its_log_and_starts_no_session(self) -> None:
        command = FakeCommand(code=4, output="no orch log")
        session = Recorder()
        reason = backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, session, command)
        self.assertIn("exit 4", reason or "")
        self.assertIn("no orch log", reason or "")
        self.assertEqual(session.prompts, [])

    def test_numbers_command_that_cannot_start_returns_reason(self) -> None:
        command = FakeCommand(error=FileNotFoundError("no such file: retro-numbers"))
        reason = backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, Recorder(), command)
        self.assertIn("could not start", reason or "")
        self.assertIn("no such file", reason or "")

    def test_numbers_command_writing_no_file_returns_reason(self) -> None:
        reason = backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, Recorder(), FakeCommand())
        self.assertEqual(reason, "retro numbers command wrote no numbers file")

    def test_failed_session_returns_its_reason(self) -> None:
        write_numbers(self.batch, TRIPPED_TEXT)
        session = Recorder(reason="session exit 1")
        self.assertEqual(backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, session, FakeCommand()), "session exit 1")

    def test_session_that_raises_returns_reason(self) -> None:
        write_numbers(self.batch, TRIPPED_TEXT)

        def broken(_prompt: str) -> str | None:
            raise OSError("claude not found")

        reason = backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, broken, FakeCommand())
        self.assertIn("claude not found", reason or "")

    def test_session_raising_runtime_error_returns_reason(self) -> None:
        write_numbers(self.batch, TRIPPED_TEXT)

        def broken(_prompt: str) -> str | None:
            raise RuntimeError("session crashed")

        reason = backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, broken, FakeCommand())
        self.assertIn("session crashed", reason or "")

    def test_unreadable_numbers_file_returns_reason(self) -> None:
        folder = self.batch / backlog_loop.BACKLOG_RETRO_DIR
        folder.mkdir(parents=True)
        (folder / backlog_loop.BACKLOG_RETRO_NUMBERS_FILE).write_bytes(b"\xff\xfe\n")
        session = Recorder()
        reason = backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, session, FakeCommand())
        self.assertIn("unreadable", reason or "")
        self.assertEqual(session.prompts, [])

    def test_numbers_file_in_phase_folder_is_read(self) -> None:
        phase = self.batch / "phase-1" / backlog_loop.BACKLOG_RETRO_DIR
        phase.mkdir(parents=True)
        (phase / backlog_loop.BACKLOG_RETRO_NUMBERS_FILE).write_text(TRIPPED_TEXT + "\n", encoding="utf-8")
        session = Recorder(causes=self.causes)
        self.assertIsNone(backlog_retro.run_retro(self.batch, NUMBERS_COMMAND, session, FakeCommand()))
        self.assertEqual(len(session.prompts), 1)


if __name__ == "__main__":
    unittest.main()
