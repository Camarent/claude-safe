"""The forms roles type a pipeline command in: `cs-qrun --cwd`, the report path of `cs-report write` as a plain argument, and the path of a refused call of
the second provider."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cs_report
from pipeline import vibe_journal, vibe_log
from pipeline.configuration import ENV_AGENT_KIND, ENV_QRUN_NO_RECORD, ENV_REPORT_FILE, ENV_REVIEW_DIR, ENV_SCRATCH_DIR, report_input_path

QRUN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qrun.py")


class _Folder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(os.path.realpath(folder.name))
        for name in ("here", "there", "scratch"):
            (self.root / name).mkdir()


class QrunFolder(_Folder):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {ENV_QRUN_NO_RECORD: "1", ENV_SCRATCH_DIR: str(self.root / "scratch")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(ENV_REVIEW_DIR, None)

    def run_q(self, *args):
        """-> the finished `cs-qrun ARGS -- <a command that writes the file made>`, started in `here`."""
        command = [sys.executable, "-I", QRUN, *args, "--", sys.executable, "-c", "open('made', 'w').close()"]
        return subprocess.run(command, cwd=self.root / "here", capture_output=True, text=True, check=False)

    def made(self):
        return sorted(path.parent.name for path in self.root.glob("*/made"))

    def test_the_command_runs_in_the_named_folder(self):
        self.assertEqual(self.run_q().returncode, 0)
        self.assertEqual(self.made(), ["here"])
        (self.root / "here" / "made").unlink()
        for folder in (str(self.root / "there"), "../there"):
            with self.subTest(folder):
                self.assertEqual(self.run_q("--cwd", folder).returncode, 0)
                self.assertEqual(self.made(), ["there"])

    def test_a_relative_log_stays_in_the_callers_folder(self):
        self.run_q("--cwd", str(self.root / "there"), "--log", "own.log")
        self.assertTrue((self.root / "here" / "own.log").is_file())

    def test_a_missing_folder_runs_nothing(self):
        done = self.run_q("--cwd", str(self.root / "gone"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("nothing was run", done.stderr)
        self.assertEqual(self.made(), [])

    def test_a_reviewer_runs_in_the_worktree_under_review_only(self):
        os.environ[ENV_REVIEW_DIR] = str(self.root / "there")
        done = self.run_q("--cwd", str(self.root / "here"))
        self.assertEqual((done.returncode, self.made()), (2, []))
        self.assertIn("outside the worktree under review", done.stderr)
        self.assertEqual(self.run_q("--cwd", str(self.root / "there")).returncode, 0)

    def test_the_log_of_a_session_is_in_its_scratch_folder(self):
        self.run_q()
        self.assertEqual(len(list((self.root / "scratch").glob("qrun-*.log"))), 1)
        os.environ[ENV_SCRATCH_DIR] = str(self.root / "gone")
        self.assertEqual(self.run_q().returncode, 0)  # no scratch folder: the temp folder, as before


class ReportPath(_Folder):
    def setUp(self):
        super().setUp()
        reports = self.root / ".work" / "s" / "reports"
        reports.mkdir(parents=True)
        self.report = reports / "report-a1.md"

    def write(self, *args):
        """-> (exit code, error text) of `cs-report write ARGS` in the session that owns the report."""
        Path(report_input_path(str(self.report))).write_text('{"verdict": "PASS"}\nnothing to fix\n', encoding="utf-8")
        err = io.StringIO()
        env = {ENV_AGENT_KIND: "reviewer", ENV_REPORT_FILE: str(self.report)}
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            return cs_report.main(["write", *args], env, self.root), err.getvalue()

    def test_the_path_is_taken_with_or_without_the_option_and_the_input_suffix(self):
        path = str(self.report)
        given = report_input_path(path)
        for args in ((), (path,), (given,), ("--report", path), ("--report", given), (path, "--report", given), (os.path.relpath(path, self.root),)):
            with self.subTest(args):
                self.report.unlink(missing_ok=True)
                self.assertEqual(self.write(*args), (0, ""))
                self.assertTrue(self.report.read_text(encoding="utf-8").startswith("VERDICT: PASS"))

    def test_another_report_is_refused_in_each_form(self):
        other = str(self.report.with_name("report-a2.md"))
        for args in ((other,), (report_input_path(other),), ("--report", other), (str(self.report), "--report", other)):
            with self.subTest(args):
                code, err = self.write(*args)
                self.assertEqual(code, 1)
                self.assertIn("report not written", err)
                self.assertFalse(self.report.exists() or os.path.exists(other))


class RefusedPath(_Folder):
    def test_a_call_is_logged_with_its_command_or_its_path(self):
        for tool_input, want in (
            ({"command": "ls", "path": "x"}, "ls"),
            ({"path": "a.py"}, "a.py"),
            ({"file_path": "b.py"}, "b.py"),
            ({"filePath": "c.py", "content": "text"}, "c.py"),
            ({"pattern": "x"}, ""),
            (None, ""),
        ):
            with self.subTest(tool_input):
                state = tempfile.mkdtemp(dir=self.root)
                vibe_log.record_call({"tool_name": "t", "tool_input": tool_input}, state)
                self.assertEqual(vibe_log.read_rows(os.path.join(state, vibe_log.CALLS_LOG)), [{"tool": "t", "command": want}])
                self.assertEqual(vibe_journal._call_row({"detail": {"input": tool_input}})["command"], want)


if __name__ == "__main__":
    unittest.main()
