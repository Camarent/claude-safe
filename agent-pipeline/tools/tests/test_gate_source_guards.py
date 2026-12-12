"""Task gate: the project's test source guards run when a test file changes (gate_source_guards.py, testrun.run)."""

import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from pipeline.configuration import SOURCE_GUARD_TESTS_KEY
from tests.support.tmpdirs import tracked_mkdtemp

GUARD = "agent-pipeline/tools/tests/test_guard_scan.py"
OTHER = "tests/test_other.py"
DOC = "docs/note.md"
TEMPLATE = "guardrun {files}"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]


def repo(config, files):
    """A git repo whose base commit holds the job brief, pipeline.json CONFIG and the FILES (path -> text)."""
    d = tracked_mkdtemp()
    os.makedirs(os.path.join(d, ".work", "s"))
    with open(os.path.join(d, ".work", "s", "t1.md"), "w") as f:
        f.write("# t\nTest: true\n")
    with open(os.path.join(d, "pipeline.json"), "w") as f:
        json.dump(config, f)
    for path, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, path)), exist_ok=True)
        with open(os.path.join(d, path), "w") as f:
            f.write(text)
    subprocess.run([*GIT, "-C", d, "init", "-q"], check=True)
    subprocess.run([*GIT, "-C", d, "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", d, "commit", "-q", "-m", "base"], check=True)
    return d


def change(d, path):
    """Commit an edit of PATH: the job base HEAD~1 then differs from the tree in that file."""
    with open(os.path.join(d, path), "a") as f:
        f.write("# changed\n")
    subprocess.run([*GIT, "-C", d, "commit", "-q", "-am", "job"], check=True)


def fake(red_guard=False):
    """-> (runner, calls): a runner that records each argv; the guardrun line exits 1 when RED_GUARD."""
    calls = []

    def runner(args, **_kw):
        calls.append(args)
        rc = 1 if red_guard and args[0] == "guardrun" else 0
        return subprocess.CompletedProcess(args, rc, "guard says no", "")

    return runner, calls


def guard_calls(calls):
    """The source guard runs: a guardrun call naming GUARD (a changed test file runs through the same template, not the guard)."""
    return [c for c in calls if c[0] == "guardrun" and GUARD in c]


def guardrun_calls(calls):
    """Every guardrun call, whatever file it names: the negative cases assert no guard runs at all."""
    return [c for c in calls if c[0] == "guardrun"]


class TestSourceGuardGate(unittest.TestCase):
    def config(self, guards=(GUARD,), template: str | None = TEMPLATE):
        cfg: dict = {SOURCE_GUARD_TESTS_KEY: list(guards)}
        if template:
            cfg["affected_test_cmd"] = template
        return cfg

    def run_job(self, d, runner):
        return testrun.run("s", "t1", d, runner=runner, scan=lambda *_a: [], diff_fn=lambda *_a: "")

    def test_changed_test_file_runs_listed_guard(self):
        d = repo(self.config(), {GUARD: "x = 1\n", OTHER: "y = 1\n"})
        change(d, OTHER)
        runner, calls = fake()
        v, _note = self.run_job(d, runner)
        self.assertEqual(v, "DONE")
        self.assertEqual(guard_calls(calls), [["guardrun", GUARD]])

    def test_red_guard_fails_with_its_output(self):
        d = repo(self.config(), {GUARD: "x = 1\n", OTHER: "y = 1\n"})
        change(d, OTHER)
        runner, _calls = fake(red_guard=True)
        v, note = self.run_job(d, runner)
        self.assertEqual(v, "FAIL")
        self.assertIn("guard says no", note)

    def test_no_test_file_changed_runs_no_guard(self):
        d = repo(self.config(), {GUARD: "x = 1\n", DOC: "a\n"})
        change(d, DOC)
        runner, calls = fake()
        self.assertEqual(self.run_job(d, runner)[0], "DONE")
        self.assertEqual(guardrun_calls(calls), [])

    def test_empty_setting_runs_no_guard(self):
        d = repo(self.config(guards=()), {GUARD: "x = 1\n", OTHER: "y = 1\n"})
        change(d, OTHER)
        runner, calls = fake()
        self.assertEqual(self.run_job(d, runner)[0], "DONE")
        self.assertEqual(guardrun_calls(calls), [["guardrun", OTHER]])

    def test_listed_file_missing_from_tree_runs_no_guard(self):
        d = repo(self.config(guards=("tests/test_gone.py",)), {OTHER: "y = 1\n"})
        change(d, OTHER)
        runner, calls = fake()
        self.assertEqual(self.run_job(d, runner)[0], "DONE")
        self.assertEqual(guardrun_calls(calls), [["guardrun", OTHER]])

    def test_no_affected_test_cmd_runs_no_guard(self):
        d = repo(self.config(template=None), {GUARD: "x = 1\n", OTHER: "y = 1\n"})
        change(d, OTHER)
        runner, calls = fake()
        self.assertEqual(self.run_job(d, runner)[0], "DONE")
        self.assertEqual(guardrun_calls(calls), [])

    def test_repo_without_claude_files_is_unchanged(self):
        d = repo({}, {OTHER: "y = 1\n"})
        change(d, OTHER)
        runner, calls = fake()
        self.assertEqual(self.run_job(d, runner)[0], "DONE")
        self.assertEqual(calls, [["true"]])


if __name__ == "__main__":
    unittest.main()
