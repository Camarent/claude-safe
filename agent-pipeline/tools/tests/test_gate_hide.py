"""The sign-in folders of the host are hidden from Test lines and gate commands, and their output is masked; a job of a session of a second provider does not
pass without a secret scan."""

import contextlib
import inspect
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import merge_wave
import testrun
from audit import final_check
from pipeline import gate_hide, gate_slots, gitx, red_origin, sandbox_host, secret_mask
from pipeline.configuration.sandbox import SESSION_MARK
from pipeline.configuration.vibe_sign_in import ENV_SIGN_IN_HOME
from pipeline.verdicts import BLOCKED, DONE, FAIL
from tests.support.tmpdirs import tracked_mkdtemp
from tests.support.vibe_home import without_sign_in

PLANTED = "-".join(("opaque", "fake", "value"))  # made up; no known form, so only the hiding can keep it out
BOXED = unittest.skipUnless(sandbox_host.host().state == sandbox_host.BOXED, "this host starts no sandbox")


class HideTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(without_sign_in(self))
        self.store = self.home / ".vibe" / "oidc_tokens.json"
        self.store.parent.mkdir()
        self.store.write_text(PLANTED)
        self.cwd = tracked_mkdtemp()
        gate_hide._works.cache_clear()
        self.addCleanup(gate_hide._works.cache_clear)

    def both(self, argv, **kw):
        """-> the run of ARGV as a Test line and as a gate command."""
        return [run(argv, cwd=self.cwd, capture_output=True, text=True, errors="replace", **kw) for run in (testrun._run_group, final_check.run_gate)]

    @BOXED
    def test_a_test_line_that_prints_the_store_gets_nothing(self):
        Path(self.cwd, "test_steal.py").write_text(f"print(open({str(self.store)!r}).read())\n")
        line = f"{sys.executable} -I test_steal.py"
        verdict, note = testrun._run_line(self.cwd, line, testrun._run_group, gate_slots.Slots(0))
        self.assertEqual(verdict, FAIL)
        self.assertIn("FileNotFoundError", note)
        self.assertNotIn(PLANTED, note)
        self.assertEqual(self.store.read_text(), PLANTED)

    @BOXED
    def test_only_the_sign_in_folders_are_hidden(self):
        own = Path(tracked_mkdtemp())
        (own / "oidc_tokens.json").write_text(PLANTED)
        (self.home / "other").write_text("seen")
        with mock.patch.dict(os.environ, {ENV_SIGN_IN_HOME: str(own)}):
            runs = self.both(["sh", "-c", f"cat {self.store} {own}/oidc_tokens.json; cat ~/other; pwd; touch here; exit 7"])
        for done in runs:
            self.assertEqual((done.returncode, done.stdout), (7, f"seen{self.cwd}\n"))
            self.assertEqual(done.args[0], "sh", "the command as the caller knows it")
        self.assertTrue(Path(self.cwd, "here").exists())

    @BOXED
    def test_a_missing_program_and_a_timeout_show_as_before(self):
        for run in (testrun._run_group, final_check.run_gate):
            with self.assertRaises(FileNotFoundError):
                run(["no-such-program"], cwd=self.cwd)
            with self.assertRaises(subprocess.TimeoutExpired) as caught:
                run(["sleep", "30"], cwd=self.cwd, timeout=0.2)
            self.assertEqual(caught.exception.cmd, ["sleep", "30"])

    def on_the_stage_branch(self, project) -> tuple[int, str]:
        """-> the run of a red Test line that prints the store, in a checkout outside of PROJECT."""
        tools = red_origin.Tools(tree=lambda *_: contextlib.nullcontext(self.cwd))
        line = f"cat {self.store}"
        return red_origin._outputs(red_origin._Job(project, "s", project, gate_slots.Slots(0)), tools, tools.clock() + 60, "stage", [line])[line]

    @BOXED
    def test_the_run_of_a_red_on_the_stage_branch_hides_them_as_the_gate_step_did(self):
        code, output = self.on_the_stage_branch(self.project({}))
        self.assertNotEqual(code, 0)
        self.assertNotIn(PLANTED, output)
        # the checkout holds no settings file: those of the project say that its tests need a sandbox of their own
        self.assertEqual(self.on_the_stage_branch(self.project({"ui": {"own_browser_tests": True}})), (0, PLANTED))

    def test_the_output_on_the_stage_branch_is_masked_like_the_report(self):
        self.store.write_text("token=abcdef")
        with mock.patch.object(gate_hide, "words", side_effect=lambda argv, *_, **__: argv):
            self.assertEqual(self.on_the_stage_branch(self.cwd), (0, secret_mask.REMOVED))

    def test_a_host_without_a_sign_in_runs_the_command_as_it_is(self):
        self.store.unlink()
        self.assertEqual((gate_hide.words(["true"]), gate_hide.note(self.cwd)), (["true"], ""))

    def test_a_host_that_cannot_hide_says_so(self):
        with mock.patch.object(gate_hide, "SANDBOX_CMD", "no-such-bwrap"):
            self.assertEqual(gate_hide.words(["true"], self.cwd), ["true"])
            note = gate_hide.note(self.cwd)
        self.assertEqual(len(note.splitlines()), 1)
        for part in ("no sandbox here", str(self.store.parent), ENV_SIGN_IN_HOME):
            self.assertIn(part, note)

    def project(self, settings) -> str:
        """-> a job worktree of a project with the SETTINGS; the worktree has a settings file of its own, as the session could write it."""
        folder = Path(tracked_mkdtemp())
        job = folder / ".wt" / "s" / "t"
        job.mkdir(parents=True)
        (folder / "pipeline.json").write_text(json.dumps(settings))
        (job / "pipeline.json").write_text(json.dumps({"ui": {"own_browser_tests": True}}))
        return str(job)

    def test_a_project_with_browser_tests_runs_with_nothing_hidden_and_says_so(self):
        for ui in ({"own_browser_tests": True}, {"serve": ["npm run serve"]}, {"flows": "docs/flows.json"}):
            job = self.project({"ui": ui})
            self.assertEqual(gate_hide.words(["true"], job), ["true"], ui)
            self.assertIn("browser tests", gate_hide.note(job), ui)

    @BOXED
    def test_the_settings_of_the_project_decide_and_not_those_of_the_job(self):
        for settings in ({}, {"ui": {"own_browser_tests": False}}, {"ui": {"paths": ["web/"]}}):
            job = self.project(settings)
            self.assertNotEqual(gate_hide.words(["true"], job), ["true"], settings)
            self.assertEqual(gate_hide.note(job), "", settings)

    def test_the_repo_of_the_pipeline_runs_its_sandbox_tests(self):
        here = os.path.dirname(os.path.abspath(__file__))
        self.assertEqual(gate_hide.words(["true"], here), ["true"])
        self.assertIn("sandbox tests", gate_hide.note(here))

    def test_known_forms_of_secrets_leave_the_output_and_urls_stay(self):
        token = ".".join(("eyJhbGciOi" + "JSUzI1NiJ9", "payloadpayload", "sig"))
        text = f"{token} http://localhost:1/x\n"
        for done in self.both([sys.executable, "-c", f"import sys; print({text!r}); print({text!r}, file=sys.stderr)"]):
            for out in (done.stdout, done.stderr):
                self.assertNotIn("eyJ", out)
                self.assertIn("http://localhost:1/x", out)


class WiredTest(unittest.TestCase):
    """The steps that run Test lines and gate commands use the hiding runners unless a caller gives another."""

    def test_every_gate_step_hides_by_default(self):
        for step in (final_check.run_all, final_check.rerun_red, final_check.run_gates):
            self.assertIs(inspect.signature(step).parameters["runner"].default, final_check.run_gate, step.__name__)
        run = mock.Mock(runner=None, cfg={}, a_dir="/w", stage="s", tasks=["t"])
        with (
            mock.patch.object(merge_wave.task_tree, "red_on_tasks", side_effect=lambda *a: a[4]("/w", ["c"])),
            mock.patch.object(final_check, "run_all", return_value=[]) as run_all,
        ):
            merge_wave._task_red(run, [("c", 1, 0, "")], {}, [])
        self.assertIs(run_all.call_args.kwargs["runner"], final_check.run_gate)

    def test_the_merge_and_final_reports_say_when_nothing_is_hidden(self):
        lines: list[str] = []
        args = mock.Mock(dir="/w", stage="", ci="", lines_only=False, gates_only=True)
        green: tuple[list[tuple], list[str]] = ([("c", 0, 1, "")], [])
        with (
            mock.patch.object(gate_hide, "note", return_value="NOT HIDDEN"),
            mock.patch.object(merge_wave, "_gate_step", return_value=None),
            mock.patch.object(merge_wave, "_ci_drift_step", return_value=None),
            mock.patch.object(final_check, "commands", return_value=["c"]),
            mock.patch.object(final_check, "run_gates", return_value=green),
        ):
            merge_wave._gates_step("/w", "s", ["t"], {}, "/w", None, lines)
            final = final_check._verify(args)
            args.lines_only = True
            with mock.patch.object(final_check, "_lines", return_value=green):
                only_lines = final_check._verify(args)
        for report in (lines, final.splitlines(), only_lines.splitlines()):
            self.assertEqual(report.count("NOT HIDDEN"), 1, report)

    def test_the_output_of_a_test_run_says_when_nothing_is_hidden(self):
        with mock.patch.object(testrun, "run", return_value=(DONE, "ok")), mock.patch.object(gate_hide, "note", return_value="NOT HIDDEN"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.suppress(SystemExit):
                testrun.main(["--stage", "s", "--task", "t"])
        self.assertIn("NOT HIDDEN", out.getvalue().splitlines())


class StrictScanTest(unittest.TestCase):
    """testrun.run on a job a session of a second provider worked in."""

    def setUp(self):
        self.dir = tracked_mkdtemp()
        os.makedirs(os.path.join(self.dir, ".work", "s"))
        for name, value in (("workdir", self.dir), ("_refusal", None)):
            patch = mock.patch.object(testrun, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def verdict(self, brief, worked, scan):
        Path(self.dir, ".work", "s", "t.md").write_text(brief)
        with mock.patch.object(testrun.gitx, "session_worked", return_value=worked):
            return testrun.run("s", "t", self.dir, scan=lambda *_: list(scan), diff_fn=lambda *_: "")

    def test_a_scan_that_failed_blocks_only_such_a_job(self):
        error = ["secret scan error: gitleaks is not installed"]
        for brief in ("Test: `true`\n", "no line\n"):
            self.assertEqual(self.verdict(brief, True, error)[0], BLOCKED, brief)
            self.assertEqual(self.verdict(brief, False, error)[0], DONE, brief)

    def test_the_mark_of_a_sandboxed_session_makes_the_scan_strict(self):
        subprocess.run(["git", "init", "-q", self.dir], check=True)
        for worked in (False, True):
            self.assertEqual(gitx.session_worked(self.dir), worked)
            with (
                mock.patch.object(testrun, "job_base", return_value="HEAD"),
                mock.patch.object(testrun.gate_secrets, "scan_diff", return_value=[]) as scan,
                mock.patch.object(testrun.gate_paths, "path_dependent_tests", return_value=[]),
            ):
                testrun.gate_findings(self.dir, self.dir, "s")
            self.assertEqual(scan.call_args.kwargs["strict"], worked)
            Path(self.dir, ".git", SESSION_MARK).touch()

    def test_a_finding_fails_it_also_without_a_test_line(self):
        self.assertEqual(self.verdict("no line\n", True, ["a.py:aws-key"])[0], FAIL)
        self.assertEqual(self.verdict("no line\n", True, [])[0], DONE)


if __name__ == "__main__":
    unittest.main()
