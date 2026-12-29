"""Fix report header parser, backlog.md line writer, and the fix_report.py CLI over both."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fix_report
from pipeline.backlog_file import BacklogStore
from pipeline.configuration import BACKLOG_NOTES_PATH, BACKLOG_PROBLEM_MAX, ENV_BACKLOG_BATCH, FIX_FILES_SEP, FIX_UNCOMMITTED_NOTE
from pipeline.fixer_report import (
    FixHeader,
    add_backlog_line,
    parse_header,
    report_decision,
    report_files,
    uncommitted,
    uncommitted_note,
)

HEADER = "ask id: a2\nstep: merge\ncause: code\nstatus: fixed\nproof command: cs-qrun -- pytest x\n"


INCIDENT_LINE = "task-8 nit (x): C1: DONE"  # a finished-work line in the one form the guard rejects: the status right after a colon


def _tmp_dir(test: unittest.TestCase) -> str:
    tmp = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
    return tmp


def _run_cli(argv: list[str]) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fix_report.main(argv)
    return code, out.getvalue()


class ParseHeaderTest(unittest.TestCase):
    def test_valid_header_gives_fields(self):
        self.assertEqual(
            parse_header(HEADER + "\nbody text\n"),
            FixHeader(ask_id="a2", step="merge", cause="code", status="fixed", proof="cs-qrun -- pytest x"),
        )

    def test_missing_line_gives_none(self):
        self.assertIsNone(parse_header("ask id: a2\nstep: merge\ncause: code\nstatus: fixed\n"))

    def test_wrong_order_gives_none(self):
        self.assertIsNone(parse_header("step: merge\nask id: a2\ncause: code\nstatus: fixed\nproof command: x\n"))

    def test_unknown_cause_gives_none(self):
        self.assertIsNone(parse_header(HEADER.replace("cause: code", "cause: magic")))

    def test_unknown_status_gives_none(self):
        self.assertIsNone(parse_header(HEADER.replace("status: fixed", "status: done")))

    def test_empty_value_gives_none(self):
        self.assertIsNone(parse_header(HEADER.replace("step: merge", "step:")))

    def test_header_only_in_body_gives_none(self):
        self.assertIsNone(parse_header("# report\n\nthe cause: code\nstatus: fixed\n"))


class ReportFilesTest(unittest.TestCase):
    def test_files_line_after_five_fields_gives_paths(self):
        self.assertEqual(report_files(HEADER + "files: pipeline/a.py, tests/test_a.py\nbody\n"), ["pipeline/a.py", "tests/test_a.py"])

    def test_no_files_line_gives_empty_list(self):
        self.assertEqual(report_files(HEADER + "\nbody text\n"), [])

    def test_files_line_before_header_gives_empty_list(self):
        self.assertEqual(report_files("files: a.py\n" + HEADER), [])

    def test_invalid_header_gives_empty_list(self):
        self.assertEqual(report_files(HEADER.replace("cause: code", "cause: magic") + "files: a.py\n"), [])

    def test_five_field_report_with_files_line_still_parses(self):
        self.assertEqual(
            parse_header(HEADER + "files: a.py\n"),
            FixHeader(ask_id="a2", step="merge", cause="code", status="fixed", proof="cs-qrun -- pytest x"),
        )


class ReportDecisionTest(unittest.TestCase):
    def test_decision_line_after_header_gives_text(self):
        self.assertEqual(report_decision(HEADER + "decision: took option B, it keeps the check\nbody\n"), "took option B, it keeps the check")

    def test_decision_line_after_files_line_gives_text(self):
        self.assertEqual(report_decision(HEADER + "files: a.py\ndecision: needs the lead: widen the gate?\n"), "needs the lead: widen the gate?")

    def test_report_without_decision_line_gives_none(self):
        self.assertIsNone(report_decision(HEADER + "files: a.py\nbody\n"))
        self.assertIsNone(report_decision(HEADER + "\nbody text\n"))

    def test_empty_decision_value_gives_none(self):
        self.assertIsNone(report_decision(HEADER + "decision:\n"))

    def test_decision_before_header_or_with_invalid_header_gives_none(self):
        self.assertIsNone(report_decision("decision: x\n" + HEADER))
        self.assertIsNone(report_decision(HEADER.replace("cause: code", "cause: magic") + "decision: x\n"))

    def test_decision_line_does_not_change_header_parse(self):
        self.assertEqual(
            parse_header(HEADER + "decision: x\n"),
            FixHeader(ask_id="a2", step="merge", cause="code", status="fixed", proof="cs-qrun -- pytest x"),
        )


class UncommittedTest(unittest.TestCase):
    def setUp(self):
        self.repo = _tmp_dir(self)
        self._git("init", "-q")
        self._git("config", "user.email", "test@example.invalid")
        self._git("config", "user.name", "test")
        self._write("clean.py", "a\n")
        self._write("dirty.py", "b\n")
        self._git("add", "clean.py", "dirty.py")
        self._git("commit", "-q", "-m", "base")
        self._write("dirty.py", "b changed\n")
        self._write("new.py", "untracked\n")

    def _git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)

    def _write(self, name: str, text: str) -> None:
        with open(os.path.join(self.repo, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_clean_modified_and_untracked_files(self):
        self.assertEqual(uncommitted(["clean.py", "dirty.py", "new.py"], Path(self.repo)), ["dirty.py", "new.py"])

    def test_all_committed_gives_empty_list(self):
        self.assertEqual(uncommitted(["clean.py"], Path(self.repo)), [])

    def test_repo_in_subdirectory_matches_paths_relative_to_repo(self):
        os.mkdir(os.path.join(self.repo, "sub"))
        self._write(os.path.join("sub", "x.py"), "x\n")
        self._git("add", "sub/x.py")
        self._git("commit", "-q", "-m", "sub")
        self._write(os.path.join("sub", "x.py"), "x changed\n")
        self._write(os.path.join("sub", "y.py"), "untracked\n")
        self.assertEqual(uncommitted(["x.py", "y.py"], Path(self.repo, "sub")), ["x.py", "y.py"])

    def test_note_names_the_uncommitted_files(self):
        self.assertEqual(uncommitted_note(["dirty.py", "new.py"]), FIX_UNCOMMITTED_NOTE.format(files=f"dirty.py{FIX_FILES_SEP}new.py"))


def _fixed_clock() -> datetime:
    return datetime(2026, 12, 10, tzinfo=UTC)


class _NoBatchEnvTest(unittest.TestCase):
    """Runs each test with CS_BACKLOG_BATCH unset; the patched environment is restored on cleanup."""

    def setUp(self):
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(ENV_BACKLOG_BATCH, None)

    def _chdir(self, path: str) -> None:
        old = os.getcwd()
        os.chdir(path)
        self.addCleanup(os.chdir, old)


class AddBacklogLineTest(_NoBatchEnvTest):
    def setUp(self):
        super().setUp()
        self.backlog = os.path.join(_tmp_dir(self), "backlog.md")
        self.store = BacklogStore(self.backlog, "proj", clock=_fixed_clock)

    def _file_bytes(self) -> bytes:
        with open(self.backlog, "rb") as fh:
            return fh.read()

    def test_finished_work_sentence_raises_and_leaves_file_unchanged(self):
        with self.assertRaises(ValueError):
            add_backlog_line(self.store, "code", INCIDENT_LINE, "fix the branch", "fixes/fix-a2.md", "partial")
        self.assertFalse(os.path.exists(self.backlog))

    def test_finished_work_sentence_keeps_existing_file_bytes(self):
        add_backlog_line(self.store, "code", "older open follow-up", "check the branch", "fixes/fix-a1.md", "partial")
        before = self._file_bytes()
        with self.assertRaises(ValueError):
            add_backlog_line(self.store, "code", INCIDENT_LINE, "fix the branch", "fixes/fix-a2.md", "partial")
        self.assertEqual(self._file_bytes(), before)

    def test_new_line_files_bug_entry_with_cause_prefix_done_and_report(self):
        outcome = add_backlog_line(self.store, "code", "retry wipes the branch", "retry keeps the branch", "fixes/fix-a2.md", "partial")
        self.assertEqual(outcome, "added")
        (entry,) = self.store.entries()
        self.assertEqual(
            (entry.kind, entry.problem, entry.done, entry.src, entry.origin),
            ("bug", "code: retry wipes the branch", "retry keeps the branch", ("fixes/fix-a2.md",), "proj"),
        )

    def test_same_cause_and_sentence_files_nothing_and_keeps_first_report(self):
        add_backlog_line(self.store, "code", "retry wipes the branch", "retry keeps the branch", "fixes/fix-a2.md", "partial")
        before = self._file_bytes()
        outcome = add_backlog_line(self.store, "code", "retry wipes the branch", "retry keeps the branch", "fixes/fix-a3.md", "partial")
        self.assertEqual(outcome, "repeat")
        self.assertEqual(self._file_bytes(), before)
        (entry,) = self.store.entries()
        self.assertEqual(entry.src, ("fixes/fix-a2.md",))

    def test_repeat_of_a_blocked_entry_files_nothing(self):
        add_backlog_line(self.store, "flaky", "gate flakes", "rerun the gate", "fixes/fix-a2.md", "partial")
        (entry,) = self.store.entries()
        self.store.block(entry.id, "waits for the owner")
        before = self._file_bytes()
        outcome = add_backlog_line(self.store, "flaky", "gate flakes", "rerun the gate", "fixes/fix-a3.md", "partial")
        self.assertEqual(outcome, "repeat")
        self.assertEqual(self._file_bytes(), before)

    def test_fixed_status_files_nothing_and_writes_no_file(self):
        outcome = add_backlog_line(self.store, "code", "retry wipes the branch", "retry keeps the branch", "fixes/fix-a2.md", "fixed")
        self.assertEqual(outcome, "solved")
        self.assertFalse(os.path.exists(self.backlog))

    def test_fixed_status_keeps_existing_open_entry_bytes(self):
        add_backlog_line(self.store, "code", "retry wipes the branch", "retry keeps the branch", "fixes/fix-a2.md", "partial")
        before = self._file_bytes()
        outcome = add_backlog_line(self.store, "code", "retry wipes the branch", "retry keeps the branch", "fixes/fix-a3.md", "fixed")
        self.assertEqual(outcome, "solved")
        self.assertEqual(self._file_bytes(), before)

    def test_unknown_status_raises_and_leaves_file_unchanged(self):
        with self.assertRaises(ValueError):
            add_backlog_line(self.store, "code", "s", "d", "fixes/fix-a2.md", "magic")
        self.assertFalse(os.path.exists(self.backlog))

    def test_other_sentence_of_same_cause_adds_entry(self):
        add_backlog_line(self.store, "code", "retry wipes the branch", "retry keeps the branch", "fixes/fix-a2.md", "partial")
        add_backlog_line(self.store, "code", "test line unpassable", "test line passes", "fixes/fix-a3.md", "partial")
        self.assertEqual(len(self.store.entries()), 2)

    def test_unknown_cause_raises_and_leaves_file_unchanged(self):
        with self.assertRaises(ValueError):
            add_backlog_line(self.store, "magic", "x", "y", "fixes/fix-a2.md", "partial")
        self.assertFalse(os.path.exists(self.backlog))

    def test_line_break_or_empty_text_raises_and_leaves_file_unchanged(self):
        cases = (("a\rb", "d", "r"), ("a b", "d", "r\rx"), ("a\u2028b", "d", "r"), ("a\nb", "d", "r"), ("", "d", "r"), ("a", "", "r"), ("a", "d\nx", "r"))
        for sentence, done, report in cases:
            with self.subTest(sentence=sentence, done=done, report=report), self.assertRaises(ValueError):
                add_backlog_line(self.store, "code", sentence, done, report, "partial")
        self.assertFalse(os.path.exists(self.backlog))

    def test_over_length_sentence_raises_and_names_the_limit(self):
        with self.assertRaises(ValueError) as ctx:
            add_backlog_line(self.store, "code", "x" * BACKLOG_PROBLEM_MAX, "retry keeps the branch", "fixes/fix-a2.md", "partial")
        self.assertIn(str(BACKLOG_PROBLEM_MAX), str(ctx.exception))
        self.assertFalse(os.path.exists(self.backlog))

    def test_write_leaves_no_temp_file_behind(self):
        add_backlog_line(self.store, "code", "s", "d", "fixes/fix-a2.md", "partial")
        add_backlog_line(self.store, "code", "t", "d", "fixes/fix-a3.md", "partial")
        self.assertEqual(os.listdir(os.path.dirname(self.backlog)), [os.path.basename(self.backlog)])


class FixReportCliTest(_NoBatchEnvTest):
    def setUp(self):
        super().setUp()
        self.dir = _tmp_dir(self)
        self.backlog = os.path.join(self.dir, "backlog.md")

    def _backlog_argv(self, sentence: str, report: str, backlog: str | None = None, status: str = "partial") -> list[str]:
        argv = ["backlog", "--cause", "code", "--sentence", sentence, "--done", "retry keeps the branch", "--report", report, "--status", status]
        return [*argv, "--backlog", backlog] if backlog is not None else argv

    def test_backlog_subcommand_adds_then_repeat_files_nothing(self):
        code, out = _run_cli(self._backlog_argv("s", "r1", self.backlog))
        self.assertEqual((code, out.strip()), (0, "added"))
        code, out = _run_cli(self._backlog_argv("s", "r2", self.backlog))
        self.assertEqual((code, out.strip()), (0, "repeat"))
        (entry,) = BacklogStore(self.backlog, "proj").entries()
        self.assertEqual((entry.problem, entry.done, entry.src), ("code: s", "retry keeps the branch", ("r1",)))

    def test_same_report_twice_changes_nothing_in_file(self):
        _run_cli(self._backlog_argv("s", "r1", self.backlog))
        with open(self.backlog, "rb") as fh:
            before = fh.read()
        code, out = _run_cli(self._backlog_argv("s", "r1", self.backlog))
        self.assertEqual((code, out.strip()), (0, "repeat"))
        with open(self.backlog, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_fixed_report_files_nothing_and_writes_no_file(self):
        code, out = _run_cli(self._backlog_argv("s", "r1", self.backlog, status="fixed"))
        self.assertEqual((code, out.strip()), (0, "solved"))
        self.assertFalse(os.path.exists(self.backlog))

    def test_backlog_without_status_is_refused_by_argparse(self):
        argv = ["backlog", "--cause", "code", "--sentence", "s", "--done", "d", "--report", "r1", "--backlog", self.backlog]
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            _run_cli(argv)
        self.assertFalse(os.path.exists(self.backlog))

    def test_backlog_empty_sentence_exits_one_with_empty_stdout(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code, out = _run_cli(self._backlog_argv("", "r1", self.backlog))
        self.assertEqual((code, out), (1, ""))

    def test_backlog_rejects_finished_work_line_and_leaves_file_unchanged(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code, out = _run_cli(self._backlog_argv(INCIDENT_LINE, "r1", self.backlog))
        self.assertEqual((code, out), (1, ""))
        self.assertFalse(os.path.exists(self.backlog))

    def test_backlog_rejects_over_length_sentence_and_names_the_limit(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, out = _run_cli(self._backlog_argv("x" * BACKLOG_PROBLEM_MAX, "r1", self.backlog))
        self.assertEqual((code, out), (1, ""))
        self.assertIn(str(BACKLOG_PROBLEM_MAX), err.getvalue())
        self.assertFalse(os.path.exists(self.backlog))

    def test_backlog_without_done_is_refused_by_argparse(self):
        argv = ["backlog", "--cause", "code", "--sentence", "s", "--report", "r1", "--backlog", self.backlog]
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            _run_cli(argv)
        self.assertFalse(os.path.exists(self.backlog))

    def test_backlog_rejects_unknown_cause_in_argparse(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            _run_cli(["backlog", "--cause", "magic", "--sentence", "s", "--done", "d", "--report", "r1", "--backlog", self.backlog])

    def test_default_file_is_notes_file_of_main_checkout(self):
        tmp = _tmp_dir(self)
        self._chdir(tmp)
        code, out = _run_cli(self._backlog_argv("s", "r1"))
        self.assertEqual((code, out.strip()), (0, "added"))
        (entry,) = BacklogStore(os.path.join(tmp, BACKLOG_NOTES_PATH), "proj").entries()
        self.assertEqual(entry.origin, Path(tmp).resolve().name)

    def test_default_file_from_linked_worktree_is_main_checkout_notes(self):
        base = Path(_tmp_dir(self)).resolve()
        main, wt = base / "main-proj", base / "wt-proj"
        main.mkdir()
        identity = ("-c", "user.email=test@example.invalid", "-c", "user.name=test")
        for args in (
            ("init", "-q"),
            ("commit", "-q", "--allow-empty", "-m", "base"),
            ("worktree", "add", "-q", str(wt)),
        ):
            subprocess.run(["git", *identity, *args], cwd=main, check=True, capture_output=True)
        self._chdir(str(wt))
        code, out = _run_cli(self._backlog_argv("s", "r1"))
        self.assertEqual((code, out.strip()), (0, "added"))
        self.assertFalse((wt / BACKLOG_NOTES_PATH).exists())
        (entry,) = BacklogStore(main / BACKLOG_NOTES_PATH, "proj").entries()
        self.assertEqual(entry.origin, "main-proj")

    def test_batch_env_sets_the_origin_batch(self):
        tmp = _tmp_dir(self)
        self._chdir(tmp)
        os.environ[ENV_BACKLOG_BATCH] = "backlog-auto-7"
        _run_cli(self._backlog_argv("s", "r1"))
        (entry,) = BacklogStore(os.path.join(tmp, BACKLOG_NOTES_PATH), "proj").entries()
        self.assertEqual(entry.origin, f"{Path(tmp).resolve().name}@backlog-auto-7")

    def test_check_subcommand_prints_header_json(self):
        path = os.path.join(self.dir, "fix-a2.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(HEADER)
        code, out = _run_cli(["check", path])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["ask_id"], "a2")

    def test_check_subcommand_exits_one_on_invalid_header(self):
        path = os.path.join(self.dir, "fix-a2.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("no header here\n")
        with contextlib.redirect_stderr(io.StringIO()):
            code, out = _run_cli(["check", path])
        self.assertEqual((code, out), (1, ""))

    def test_check_subcommand_exits_one_on_missing_file(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code, _ = _run_cli(["check", os.path.join(self.dir, "absent.md")])
        self.assertEqual(code, 1)

    def test_check_subcommand_exits_one_on_binary_file(self):
        path = os.path.join(self.dir, "fix-bin.md")
        with open(path, "wb") as fh:
            fh.write(b"\xff\xfe\x00 not utf-8")
        with contextlib.redirect_stderr(io.StringIO()):
            code, out = _run_cli(["check", path])
        self.assertEqual((code, out), (1, ""))


if __name__ == "__main__":
    unittest.main()
