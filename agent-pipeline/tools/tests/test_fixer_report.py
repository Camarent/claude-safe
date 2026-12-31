"""Fix report readers: the header, the optional lines, and the changed files that are not committed."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import FIX_FILES_SEP, FIX_UNCOMMITTED_NOTE
from pipeline.fixer_report import (
    FixHeader,
    parse_header,
    report_decision,
    report_files,
    report_root_cause,
    uncommitted,
    uncommitted_note,
)

HEADER = "ask id: a2\nstep: merge\ncause: code\nstatus: fixed\nproof command: cs-qrun -- pytest x\n"


def _tmp_dir(test: unittest.TestCase) -> str:
    tmp = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
    return tmp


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


class RootCauseTest(unittest.TestCase):
    def test_each_form_is_read_after_the_other_lines(self):
        for value in ("fixed", "task L12 in the project", "task #7 in the pipeline project"):
            with self.subTest(value=value):
                text = HEADER + f"files: a.py\ndecision: x\nroot cause: {value}\n\nbody\n"
                self.assertEqual((report_root_cause(text), report_decision(text)), (value, "x"))

    def test_another_text_or_no_line_gives_an_empty_text(self):
        for line in ("", "root cause: worked around it\n", "root cause: task L12\n"):
            self.assertEqual(report_root_cause(HEADER + line), "")


if __name__ == "__main__":
    unittest.main()
