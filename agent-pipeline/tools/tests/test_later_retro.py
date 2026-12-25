"""The later-loop retro: numbers by script, one session only when a signal trips, no second session, failures returned as reasons."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import later_retro
from pipeline.configuration import later_loop
from retro.retro_numbers import render
from tests.support.tmpdirs import tracked_mkdtemp

TRIPPED_SIGNAL = "gate-red"
QUIET_TEXT = render([], [], 0)
TRIPPED_TEXT = render([(TRIPPED_SIGNAL, "the gate stayed red")], [], 0)
COPY_SCRIPT = "import shutil, sys; shutil.copy(sys.argv[1], sys.argv[2])"
FAIL_SCRIPT = "import sys; sys.stderr.write('no orch log'); sys.exit(4)"


def numbers_path(batch_dir: Path) -> Path:
    folder = batch_dir / later_loop.LATER_RETRO_DIR
    folder.mkdir(parents=True, exist_ok=True)
    return folder / later_loop.LATER_RETRO_NUMBERS_FILE


def write_numbers(batch_dir: Path, text: str) -> None:
    numbers_path(batch_dir).write_text(text + "\n", encoding="utf-8")


class Recorder:
    """A fake session: records each prompt and returns the reason it was given."""

    def __init__(self, reason: str | None = None) -> None:
        self.prompts: list[str] = []
        self.reason = reason

    def __call__(self, prompt: str) -> str | None:
        self.prompts.append(prompt)
        return self.reason


class LaterRetroTest(unittest.TestCase):
    def setUp(self) -> None:
        self.batch = Path(tracked_mkdtemp())
        self.no_command = [sys.executable, "-I", "-c", "raise SystemExit(9)"]  # must never run when a numbers file exists

    def test_tripped_file_starts_one_session_naming_numbers_and_causes(self) -> None:
        write_numbers(self.batch, TRIPPED_TEXT)
        session = Recorder()
        self.assertIsNone(later_retro.run_retro(self.batch, self.no_command, session))
        self.assertEqual(len(session.prompts), 1)
        prompt = session.prompts[0]
        self.assertIn(str(numbers_path(self.batch)), prompt)
        self.assertIn(str(self.batch / later_loop.LATER_RETRO_DIR / later_loop.LATER_RETRO_CAUSES_FILE), prompt)
        self.assertIn("cs-later add", prompt)

    def test_quiet_file_starts_no_session(self) -> None:
        write_numbers(self.batch, QUIET_TEXT)
        session = Recorder()
        self.assertIsNone(later_retro.run_retro(self.batch, self.no_command, session))
        self.assertEqual(session.prompts, [])

    def test_existing_causes_file_starts_no_second_session(self) -> None:
        write_numbers(self.batch, TRIPPED_TEXT)
        causes = self.batch / later_loop.LATER_RETRO_DIR / later_loop.LATER_RETRO_CAUSES_FILE
        causes.write_text("gate-red: the fixer changed nothing\n", encoding="utf-8")
        session = Recorder()
        self.assertIsNone(later_retro.run_retro(self.batch, self.no_command, session))
        self.assertEqual(session.prompts, [])

    def test_missing_numbers_file_runs_the_numbers_command_first(self) -> None:
        source = Path(tracked_mkdtemp()) / "numbers.md"
        source.write_text(TRIPPED_TEXT + "\n", encoding="utf-8")
        command = [sys.executable, "-I", "-c", COPY_SCRIPT, str(source), str(numbers_path(self.batch))]
        session = Recorder()
        self.assertIsNone(later_retro.run_retro(self.batch, command, session))
        self.assertEqual(len(session.prompts), 1)

    def test_failed_numbers_command_returns_reason_and_starts_no_session(self) -> None:
        command = [sys.executable, "-I", "-c", FAIL_SCRIPT]
        session = Recorder()
        reason = later_retro.run_retro(self.batch, command, session)
        self.assertIn("exit 4", reason or "")
        self.assertIn("no orch log", reason or "")
        self.assertEqual(session.prompts, [])

    def test_failed_session_returns_its_reason(self) -> None:
        write_numbers(self.batch, TRIPPED_TEXT)
        session = Recorder(reason="session exit 1")
        self.assertEqual(later_retro.run_retro(self.batch, self.no_command, session), "session exit 1")

    def test_session_that_raises_returns_reason(self) -> None:
        write_numbers(self.batch, TRIPPED_TEXT)

        def broken(_prompt: str) -> str | None:
            raise OSError("claude not found")

        reason = later_retro.run_retro(self.batch, self.no_command, broken)
        self.assertIn("claude not found", reason or "")

    def test_session_raising_runtime_error_returns_reason(self) -> None:
        write_numbers(self.batch, TRIPPED_TEXT)

        def broken(_prompt: str) -> str | None:
            raise RuntimeError("session crashed")

        reason = later_retro.run_retro(self.batch, self.no_command, broken)
        self.assertIn("session crashed", reason or "")

    def test_unreadable_numbers_file_returns_reason(self) -> None:
        folder = self.batch / later_loop.LATER_RETRO_DIR
        folder.mkdir(parents=True)
        (folder / later_loop.LATER_RETRO_NUMBERS_FILE).write_bytes(b"\xff\xfe\n")
        session = Recorder()
        reason = later_retro.run_retro(self.batch, self.no_command, session)
        self.assertIn("unreadable", reason or "")
        self.assertEqual(session.prompts, [])

    def test_numbers_file_in_phase_folder_is_read(self) -> None:
        phase = self.batch / "phase-1" / later_loop.LATER_RETRO_DIR
        phase.mkdir(parents=True)
        (phase / later_loop.LATER_RETRO_NUMBERS_FILE).write_text(TRIPPED_TEXT + "\n", encoding="utf-8")
        session = Recorder()
        self.assertIsNone(later_retro.run_retro(self.batch, self.no_command, session))
        self.assertEqual(len(session.prompts), 1)


if __name__ == "__main__":
    unittest.main()
