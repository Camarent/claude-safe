"""The proof scripts of an examiner (exam_scripts): the one folder it may write, what a run of a script says, and the FIXES report that needs them."""

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cs_report
import review_guard
from pipeline import cleanup, exam_scripts, report_guard, session
from pipeline.configuration import ENV_AGENT_KIND, ENV_REPORT_FILE, ENV_REPORT_STEP, report_input_path
from pipeline.configuration.entry_flow import RERUN_FIXED, RERUN_NOT_RUN, RERUN_THERE
from pipeline.configuration.verdicts import REPORT_ONLY_AGENTS
from tests.support.entry_stage import FAULT, L7
from tests.support.tmpdirs import tracked_mkdtemp

THERE = "#!/bin/sh\ntest -f broken && { echo 'FAULT: 3 rows in, 1 out'; exit 1; }\necho 'GONE: 3 rows out'\n"
STEP = "audit-exam-L7"


class ScriptStage(unittest.TestCase):
    """A project that is its own repo, with the fault in it: the file `broken`."""

    def setUp(self):
        self.d = Path(tracked_mkdtemp()).resolve()
        self.stage = self.d / ".work" / "s"
        for name in ("reports", "feedback", "exam/L7"):
            (self.stage / name).mkdir(parents=True)
        (self.stage / "feedback" / "entries.md").write_text(L7 + "\n", encoding="utf-8")
        (self.d / "broken").touch()
        self.report = self.stage / "reports" / "report-a1.md"
        self.script = self.stage / "exam" / "L7" / "E1.sh"

    def shown(self, text):
        self.script.write_text(text, encoding="utf-8")
        return exam_scripts.run(str(self.script), str(self.d), str(self.stage))


class RunTest(ScriptStage):
    def test_it_runs_in_the_repo_and_says_there_or_fixed(self):
        self.assertEqual(self.shown(THERE), exam_scripts.Shown(RERUN_THERE, "FAULT: 3 rows in, 1 out"))
        (self.d / "broken").unlink()
        self.assertEqual(self.shown(THERE), exam_scripts.Shown(RERUN_FIXED, "GONE: 3 rows out"))

    def test_any_language_with_a_shebang(self):
        self.assertEqual(self.shown(f"#!{sys.executable} -I\nprint('FAULT: x')\nraise SystemExit(1)\n").state, RERUN_THERE)

    def test_a_crash_a_bare_exit_code_and_no_shebang_prove_nothing(self):
        for text in (
            f"#!{sys.executable}\nimport moved_away\n",
            "#!/bin/sh\nexit 1\n",
            "#!/bin/sh\nexit 0\n",
            "#!/bin/sh\necho 'FAULT: x'\nexit 2\n",
            "#!/bin/sh\necho 'FAULT: x'\n",
            "echo 'FAULT: x'\nexit 1\n",
            "#!/no/such/program\n",
        ):
            with self.subTest(text):
                self.assertEqual(self.shown(text).state, RERUN_NOT_RUN)

    def test_a_script_that_hangs_is_stopped(self):
        with mock.patch.object(exam_scripts, "EXAM_SCRIPT_TIMEOUT_S", 1):
            self.assertIn("timed out", self.shown("#!/bin/sh\nsleep 30\n").said)

    def test_two_files_for_one_finding_are_no_script(self):
        self.script.touch()
        self.assertTrue(exam_scripts.script_of(str(self.stage), "L7", "E1"))
        self.script.with_suffix(".py").touch()
        self.assertEqual(exam_scripts.script_of(str(self.stage), "L7", "E1"), "")
        self.assertEqual(exam_scripts.script_of(str(self.stage), "L7", "E2"), "")


class WriteRuleTest(ScriptStage):
    """The real refusal: twelve sessions put their check in the scratch folder, as their brief said, and the hook denied each one."""

    def denied(self, path, agent="examiner"):
        return bool(report_guard.deny_reason(str(path), str(self.d), str(self.report), agent))

    def test_the_examiner_may_write_its_scripts_and_nothing_more(self):
        self.assertFalse(self.denied(self.script))
        self.assertFalse(self.denied(report_input_path(str(self.report))))
        os.symlink(self.d, self.stage / "exam" / "up")
        for path in (
            self.stage / "tmp" / "chk.py",
            self.d / "app.py",
            self.stage / "exam",
            self.stage / "exam" / ".." / "TASKS.md",
            self.stage / "exam/up/app.py",
        ):
            with self.subTest(path):
                self.assertTrue(self.denied(path))

    def test_no_other_agent_may(self):
        for agent in REPORT_ONLY_AGENTS:
            with self.subTest(agent):
                self.assertEqual(self.denied(self.script, agent), agent != "examiner")

    def test_a_linked_scripts_folder_is_refused(self):
        self.script.parent.rmdir()
        (self.stage / "exam").rmdir()
        os.symlink(self.d, self.stage / "exam")
        self.assertTrue(self.denied(self.stage / "exam" / "app.py"))

    def test_the_hook_lets_the_script_through(self):
        for name, denied in (("exam/L7/E1.py", False), ("tmp/E1.py", True)):
            call = {"tool_name": "Write", "tool_input": {"file_path": str(self.stage / name), "content": "x"}, "cwd": str(self.d), "agent_type": "examiner"}
            env = {k: v for k, v in os.environ.items() if not k.startswith("PIPELINE_")} | session.report_env("examiner", str(self.report), STEP)
            done = subprocess.run(
                [sys.executable, "-I", review_guard.__file__],
                input=json.dumps(call),
                capture_output=True,
                text=True,
                timeout=60,
                env=env,
                cwd=self.d,
                check=True,
            )
            with self.subTest(name):
                self.assertEqual("deny" in done.stdout, denied, done.stdout)

    def test_cleanup_keeps_the_scripts(self):
        self.script.write_text(THERE, encoding="utf-8")
        subprocess.run(["git", "init", "-q", str(self.d)], check=True)
        cleanup.cleanup(str(self.d), tmp_root=tracked_mkdtemp(), now=10**10)
        self.assertTrue(self.script.is_file())


class ReportTest(ScriptStage):
    def write(self, word="FIXES", status="partly met", *findings):
        exam = {"status": status, "findings": list(findings), "unchecked": []}
        text = json.dumps({"verdict": word, "examination": exam}) + "\n# examiner, b (abcdef1)\n- cut: ran"
        Path(report_input_path(str(self.report))).write_text(text, encoding="utf-8")
        err = io.StringIO()
        env = {ENV_AGENT_KIND: "examiner", ENV_REPORT_FILE: str(self.report), ENV_REPORT_STEP: STEP}
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = cs_report.main(["write"], env, self.d)
        return code, err.getvalue()

    def test_fixes_without_a_script_is_refused_and_says_where_it_goes(self):
        code, err = self.write("FIXES", "partly met", FAULT)
        self.assertEqual(code, 1)
        self.assertIn(f"E1 needs one script `{self.stage}/exam/L7/E1.<extension>`", err)
        self.assertFalse(self.report.exists())

    def test_fixes_needs_a_script_that_shows_the_fault_now(self):
        self.script.write_text(THERE, encoding="utf-8")
        self.assertEqual(self.write("FIXES", "partly met", FAULT), (0, ""))
        (self.d / "broken").unlink()
        code, err = self.write("FIXES", "partly met", FAULT)
        self.assertEqual(code, 1)
        self.assertIn("does not show the fault of E1 now (fixed: GONE: 3 rows out)", err)

    def test_each_blocking_finding_needs_its_own_and_a_small_one_none(self):
        self.script.write_text(THERE, encoding="utf-8")
        code, err = self.write("FIXES", "partly met", FAULT, {**FAULT, "id": "E2"}, {**FAULT, "id": "E3", "severity": "low"})
        self.assertEqual(code, 1)
        self.assertIn("E2 needs one script", err)
        self.assertNotIn("E3", err)

    def test_clean_needs_none(self):
        self.assertEqual(self.write("CLEAN", "met", {**FAULT, "severity": "low"}), (0, ""))


if __name__ == "__main__":
    unittest.main()
