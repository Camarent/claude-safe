"""Fix report header parser, later.md line writer, and the fix_report.py CLI over both."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fix_report
from pipeline.configuration import LATER_NOTES_PATH
from pipeline.fixer_report import FixHeader, add_later_line, parse_header

HEADER = "ask id: a2\nstep: merge\ncause: code\nstatus: fixed\nproof command: cs-qrun -- pytest x\n"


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


class AddLaterLineTest(unittest.TestCase):
    def setUp(self):
        self.later = os.path.join(_tmp_dir(self), "later.md")

    def _lines(self) -> list[str]:
        with open(self.later, encoding="utf-8") as fh:
            return fh.read().splitlines()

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
