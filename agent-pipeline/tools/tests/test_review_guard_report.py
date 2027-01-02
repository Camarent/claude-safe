import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import review_guard
from pipeline import briefs_text
from pipeline.configuration import ENV_REPORT_FILE, ENV_SCRATCH_DIR, NO_REVIEW_ROOT, WORK_DIR, report_input_path

GUARD = os.path.abspath(review_guard.__file__)
PHASE_STAGE = "backlog-batch-9/phases/01-01-gaps-denials-rounds"


def web_tester_report(main):
    """The web-tester's report path under MAIN, read from the text briefs_text.tail gives it (not a copy of it)."""
    tail = briefs_text.tail(types.SimpleNamespace(stage=PHASE_STAGE, dir=main), "web1", "PASS|FAIL|BLOCKED", "your full report")
    return f"{main}/{re.findall(r'[.]work/[^ ]+[.]md', tail)[0]}"


class ReportMainPathTest(unittest.TestCase):
    """A linked worktree may name the reviewer's report by its main-checkout path; every other main path stays denied."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = os.path.realpath(t.name)
        self.main = f"{self.t}/main"
        self.wt = f"{self.main}/.wt/job"
        os.makedirs(self.main)
        self.git("init", "-q", cwd=self.main)
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init", cwd=self.main)
        self.git("worktree", "add", "-q", "-b", "job", self.wt, cwd=self.main)

    def git(self, *args, cwd):
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

    def test_report_file_in_main_checkout_allowed(self):  # C1
        report = f"{self.main}/{WORK_DIR}/pipeline-tuning/reports/report-a4.md"
        self.assertEqual(review_guard.main_checkout_why(report, self.wt), "")

    def test_phase_stage_report_allowed(self):  # C1: regression pin, not a red repro: the denial does not reproduce on the base
        report = web_tester_report(self.main)
        self.assertIn(f"{WORK_DIR}/{PHASE_STAGE}/reports/report-web1.md", report)
        self.assertEqual(review_guard.main_checkout_why(report, self.wt), "")

    def test_a_report_input_in_a_wrong_folder_is_told_the_real_path(self):
        report = f"{self.main}/{WORK_DIR}/s/reports/report-a1.md"
        folders = (
            f"{self.main}/.wt/s/reports",
            f"{self.main}/.wt/{WORK_DIR}/s/reports",
            f"{self.wt}/{WORK_DIR}/s/reports",
            f"{self.main}/{WORK_DIR}/other/reports",
            self.t,
        )
        for wrong in (f"{folder}/{name}" for folder in folders for name in ("report-a1.md.in", "report-a1.md")):
            out = self.hook(wrong, report)
            self.assertIn(f"Write your report input to {report_input_path(report)} ", out, wrong)
            self.assertNotIn("worktree-relative", out, wrong)
        for right in (report, report_input_path(report), f"{self.wt}/src/a.py", f"{self.t}/notes.md"):
            self.assertEqual(self.hook(right, report), "", right)
        self.assertIn("worktree-relative", self.hook(f"{self.main}/src/a.py", report), "another file keeps its own text")

    def hook(self, path, report):
        """-> the deny text of the hook for a Write of PATH by a dev in the job worktree whose own report is REPORT; "" when it is allowed."""
        payload = json.dumps({"tool_name": "Write", "tool_input": {"file_path": path}, "cwd": self.wt})
        env = {"PATH": os.environ["PATH"], "HOME": self.t, ENV_REPORT_FILE: report, ENV_SCRATCH_DIR: self.t}
        out = subprocess.run([sys.executable, "-I", GUARD], check=True, input=payload, capture_output=True, text=True, timeout=30, env=env, cwd=os.sep).stdout
        return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out else ""

    def test_fix_report_of_the_fixer_allowed(self):
        """A fixer whose shell is in a job worktree writes its fix report in the main checkout."""
        for stage in ("pipeline-tuning", PHASE_STAGE):
            report = f"{self.main}/{WORK_DIR}/{stage}/fixes/fix-task-10.md"
            for path in (report, report_input_path(report)):
                self.assertEqual(review_guard.main_checkout_why(path, self.wt), "", path)

    def test_other_files_near_a_fix_report_still_denied(self):
        work = f"{self.main}/{WORK_DIR}"
        decoys = [
            f"{work}/s/fixes/notes.md",
            f"{work}/s/fixes/fix-a.py",
            f"{work}/s/fixes/sub/fix-a.md",
            f"{work}/fixes/fix-a.md",
            f"{self.main}/fixes/fix-a.md",
        ]
        for path in decoys:
            self.assertIn("Edit the job worktree, not the main checkout", review_guard.main_checkout_why(path, self.wt), path)

    def test_a_fix_report_is_no_report_of_the_reviewer(self):
        fix = f"{self.main}/{WORK_DIR}/s/fixes/fix-a.md"
        self.assertNotEqual(review_guard.verdict({"tool_name": "Write", "tool_input": {"file_path": fix}}, self.wt), "")

    def test_reviewer_mutation_in_the_main_checkout_is_refused(self):
        """The edit of a mutation check, by the Edit tool or by the shell, is refused outside the job worktree and allowed in it."""
        for root, denied in ((self.main, True), (self.wt, False)):
            for call in (
                {"tool_name": "Edit", "tool_input": {"file_path": f"{root}/src/a.py"}},
                {"tool_name": "Bash", "tool_input": {"command": f"sed -i s/a/b/ {root}/src/a.py"}, "cwd": self.main},
            ):
                self.assertEqual(bool(review_guard.verdict(call, self.wt)), denied, call)

    def test_reviewer_test_run_outside_the_worktree_is_refused(self):
        """The reviewer session starts in the main checkout: a run there tests unmutated code, so the check would say nothing."""
        run = "cs-qrun -- scripts/dev.sh test test_a.py"
        for cmd in (run, f"timeout 60 {run}", f"python3 -I /x/tools/qrun.py -- pytest && {run}", f"cd {self.t} && {run}", f"snip run {run}"):
            why = review_guard.bash_verdict(cmd, self.main, self.wt)
            self.assertIn(f"cd {self.wt} && cs-qrun -- <test command>", why, cmd)
        for target in ("2>/dev/null", "2> /dev/null", ">/dev/null 2>&1"):  # a redirect on the cd moves nothing
            self.assertEqual(review_guard.bash_verdict(f"cd {self.wt} {target} && {run}", self.main, self.wt), "", target)
            self.assertIn("Run tests in the job worktree", review_guard.bash_verdict(f"cd {self.t} {target} && {run}", self.main, self.wt), target)
        for cmd, cwd in ((run, self.wt), (f"cd {self.wt} && {run}", self.main), ("grep -rn cs-qrun docs", self.main)):
            self.assertEqual(review_guard.bash_verdict(cmd, cwd, self.wt), "", cmd)

    def refused_runs(self):
        """-> runs that name the worktree or look as if, and test (or may test) the main checkout."""
        wt, main = self.wt, self.main
        return (
            f"cs-qrun --cwd {main} -- pytest {wt}/tests/test_a.py",
            f"cs-qrun --cwd {wt}/../.. -- pytest",
            f"cs-qrun --cwd {wt} --cwd {main} -- pytest",
            f"cs-qrun --cwd={main} -- pytest",
            f"cs-qrun --cwd {wt}x -- pytest",
            "cs-qrun -- pytest tests/test_a.py",
            "cs-qrun -- npm test --prefix extension",
            f"cs-qrun -- npm test --prefix {main}/extension",
            f"cs-qrun -- npm test --prefix {wt}/extension --prefix {main}/extension",
            f"cs-qrun -- npm test --prefix {wt}/extension -- {main}/extension/a.test.ts",
            f"cs-qrun -- npm test --prefix {wt}/extension -- ../../../extension/a.test.ts",
            f"cs-qrun -- npm test --prefix={wt}/../../extension",
            f"cs-qrun -- scripts/dev.sh test --prefix {wt}",
            f"cs-qrun -- scripts/dev.sh test {wt}/tests/test_a.py",
            f"cs-qrun -- .venv/bin/pytest {wt}/tests/test_a.py",
            f"cs-qrun -- {main}/.venv/bin/pytest {wt}/tests/test_a.py",
            f"cs-qrun -- pytest {wt}/tests/test_a.py tests/test_b.py",
            f"cs-qrun -- pytest --rootdir={main} {wt}/tests/test_a.py",
            f"cs-qrun -- python3 -m pytest {wt}/tests/test_a.py",  # python imports from the folder it starts in
            f"cs-qrun -- bash -c 'cd {main} && pytest {wt}/tests/test_a.py'",
            f"cs-qrun -- bash {wt}/scripts/dev.sh test",
            f"cs-qrun -- env -C {wt} bash -c 'cd {main} && pytest'",
        )

    def test_a_run_that_names_the_worktree_but_tests_other_code_is_refused(self):
        wraps = ("{}", "ls; {}", "git status && {}", "timeout 60 {}", "env {}", "snip run -- {}", '"/usr/local/bin/snip" run -- {}')
        for run in self.refused_runs():
            for wrap in wraps:
                with self.subTest(wrap.format(run)):
                    self.assertIn("Run tests in the job worktree", review_guard.bash_verdict(wrap.format(run), self.main, self.wt))
            if "'" not in run:
                with self.subTest(f"bash -c {run}"):
                    self.assertIn("Run tests in the job worktree", review_guard.bash_verdict(f"bash -c '{run}'", self.main, self.wt))

    def test_a_run_that_names_the_worktree_as_its_place_passes(self):
        wt = self.wt
        for run in (
            f"cs-qrun --cwd {wt} -- scripts/dev.sh test a",
            f"python3 -I /opt/tools/qrun.py --cwd={wt} -- pytest tests/test_a.py 2>&1",
            f"cs-qrun -- npm test --prefix {wt}/extension -- tests/a.test.ts 2>&1 | tail -40",
            f"cs-qrun -- npm test --prefix={wt}/extension",
            f"cs-qrun -- make -C {wt} test",
            f"cs-qrun -- {wt}/.venv/bin/pytest -q -p no:cacheprovider {wt}/tests/test_a.py -k 'one or two'",
            f"cs-qrun -- python3 -I -m pytest -q {wt}/tests/test_a.py",
            f"cs-qrun -- {wt}/scripts/dev.sh test",
        ):
            with self.subTest(run):
                self.assertEqual(review_guard.bash_verdict(run, self.main, self.wt), "")

    def test_reviewer_without_a_worktree_may_run_tests(self):
        for root in (review_guard.NO_WORKTREE, NO_REVIEW_ROOT):
            self.assertEqual(review_guard.bash_verdict("cs-qrun -- scripts/dev.sh check", self.main, root), "")

    def test_other_main_path_still_denied(self):  # C1: a source file, and a non-report file under .work/
        for path in (f"{self.main}/src/a.py", f"{self.main}/{WORK_DIR}/pipeline-tuning/notes.md"):
            why = review_guard.main_checkout_why(path, self.wt)
            self.assertIn("Edit the job worktree, not the main checkout", why, path)

    def test_decoy_non_report_in_phase_stage_still_denied(self):  # C2: a file beside the phase reports/ folder is not a report
        decoy = f"{self.main}/{WORK_DIR}/feature/phases/01-01-x/notes.md"
        why = review_guard.main_checkout_why(decoy, self.wt)
        self.assertIn("Edit the job worktree, not the main checkout", why)

    def test_hook_denial_is_logged(self):  # C3: a denied Edit writes one line to the stage scratch log
        scratch = f"{self.t}/scratch"
        os.makedirs(scratch)
        payload = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": f"{self.main}/src/a.py"}, "cwd": self.wt})
        env = {k: v for k, v in os.environ.items() if k != ENV_SCRATCH_DIR}
        env[ENV_SCRATCH_DIR] = scratch
        out = subprocess.run([sys.executable, "-I", GUARD], check=False, input=payload, capture_output=True, text=True, timeout=30, env=env, cwd=os.sep)
        self.assertIn("permissionDecision", out.stdout)
        with open(os.path.join(scratch, "denials.jsonl"), encoding="utf-8") as f:
            lines = [json.loads(x) for x in f.read().splitlines()]
        self.assertEqual([x["rule"] for x in lines], ["main_checkout"])
        self.assertEqual(lines[0]["command"], f"{self.main}/src/a.py")
        self.assertEqual(lines[0]["cwd"], self.wt)


if __name__ == "__main__":
    unittest.main()
