"""Fix report header parser, later.md line writer, and the fix_report.py CLI over both."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fix_report
from pipeline.configuration import FIX_FILES_SEP, FIX_UNCOMMITTED_NOTE, LATER_NOTES_PATH
from pipeline.fixer_report import FixHeader, add_later_line, parse_header, report_files, uncommitted, uncommitted_note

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


class AddLaterLineTest(unittest.TestCase):
    def setUp(self):
        self.later = os.path.join(_tmp_dir(self), "later.md")

    def _lines(self) -> list[str]:
        with open(self.later, encoding="utf-8") as fh:
            return fh.read().splitlines()

    def test_finished_work_sentence_raises_and_leaves_file_unchanged(self):
        with self.assertRaises(ValueError):
            add_later_line(self.later, "2026-12-10", "code", INCIDENT_LINE, "fixes/fix-a2.md")
        self.assertFalse(os.path.exists(self.later))

    def test_finished_work_sentence_keeps_existing_file_bytes(self):
        with open(self.later, "wb") as fh:
            fh.write(b"- 2026-12-09 [code] older open follow-up | reports: fixes/fix-a1.md\n")
        with open(self.later, "rb") as fh:
            before = fh.read()
        with self.assertRaises(ValueError):
            add_later_line(self.later, "2026-12-10", "code", INCIDENT_LINE, "fixes/fix-a2.md")
        with open(self.later, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_missing_file_is_created_with_one_line(self):
        added = add_later_line(self.later, "2026-12-10", "code", "retry wipes the branch", "fixes/fix-a2.md")
        self.assertTrue(added)
        self.assertEqual(
            self._lines(),
            ["- 2026-12-10 [code] retry wipes the branch | reports: fixes/fix-a2.md"],
        )

    def test_same_cause_and_sentence_adds_only_report_path(self):
        add_later_line(self.later, "2026-12-10", "code", "retry wipes the branch", "fixes/fix-a2.md")
        added = add_later_line(self.later, "2026-12-11", "code", "retry wipes the branch", "fixes/fix-a3.md")
        self.assertFalse(added)
        self.assertEqual(
            self._lines(),
            ["- 2026-12-10 [code] retry wipes the branch | reports: fixes/fix-a2.md, fixes/fix-a3.md"],
        )

    def test_same_report_twice_changes_nothing(self):
        add_later_line(self.later, "2026-12-10", "flaky", "gate flakes", "fixes/fix-a2.md")
        add_later_line(self.later, "2026-12-10", "flaky", "gate flakes", "fixes/fix-a2.md")
        self.assertEqual(len(self._lines()), 1)

    def test_other_sentence_of_same_cause_adds_line(self):
        add_later_line(self.later, "2026-12-10", "code", "retry wipes the branch", "fixes/fix-a2.md")
        add_later_line(self.later, "2026-12-10", "code", "test line unpassable", "fixes/fix-a3.md")
        self.assertEqual(len(self._lines()), 2)

    def test_unknown_cause_raises(self):
        with self.assertRaises(ValueError):
            add_later_line(self.later, "2026-12-10", "magic", "x", "fixes/fix-a2.md")

    def test_line_break_in_sentence_or_report_raises(self):
        for sentence, report in (("a\rb", "r"), ("a b", "r\rx"), ("a\u2028b", "r"), ("a\nb", "r"), ("", "r")):
            with self.subTest(sentence=sentence, report=report), self.assertRaises(ValueError):
                add_later_line(self.later, "2026-12-10", "code", sentence, report)
        self.assertFalse(os.path.exists(self.later))

    def test_write_leaves_no_temp_file_behind(self):
        add_later_line(self.later, "2026-12-10", "code", "s", "fixes/fix-a2.md")
        add_later_line(self.later, "2026-12-10", "code", "s", "fixes/fix-a3.md")
        self.assertEqual(os.listdir(os.path.dirname(self.later)), [os.path.basename(self.later)])

    def test_none_path_uses_later_notes_path_in_working_dir(self):
        tmp = _tmp_dir(self)
        old = os.getcwd()
        os.chdir(tmp)
        self.addCleanup(os.chdir, old)
        add_later_line(None, "2026-12-10", "other", "x", "fixes/fix-a2.md")
        self.assertTrue(os.path.isfile(os.path.join(tmp, LATER_NOTES_PATH)))


class FixReportCliTest(unittest.TestCase):
    def setUp(self):
        self.dir = _tmp_dir(self)

    def test_later_subcommand_adds_then_extends(self):
        later = os.path.join(self.dir, "later.md")
        code, out = _run_cli(["later", "--cause", "code", "--sentence", "s", "--report", "r1", "--date", "2026-12-10", "--later", later])
        self.assertEqual((code, out.strip()), (0, "added"))
        code, out = _run_cli(["later", "--cause", "code", "--sentence", "s", "--report", "r2", "--date", "2026-12-10", "--later", later])
        self.assertEqual((code, out.strip()), (0, "extended"))
        with open(later, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "- 2026-12-10 [code] s | reports: r1, r2\n")

    def test_later_empty_sentence_exits_one_with_empty_stdout(self):
        later = os.path.join(self.dir, "later.md")
        with contextlib.redirect_stderr(io.StringIO()):
            code, out = _run_cli(["later", "--cause", "code", "--sentence", "", "--report", "r1", "--date", "2026-12-10", "--later", later])
        self.assertEqual((code, out), (1, ""))

    def test_later_rejects_finished_work_line_and_leaves_file_unchanged(self):
        later = os.path.join(self.dir, "later.md")
        with contextlib.redirect_stderr(io.StringIO()):
            code, out = _run_cli(["later", "--cause", "code", "--sentence", INCIDENT_LINE, "--report", "r1", "--date", "2026-12-10", "--later", later])
        self.assertEqual((code, out), (1, ""))
        self.assertFalse(os.path.exists(later))

    def test_later_rejects_unknown_cause_in_argparse(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            _run_cli(["later", "--cause", "magic", "--sentence", "s", "--report", "r1", "--later", os.path.join(self.dir, "l.md")])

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
