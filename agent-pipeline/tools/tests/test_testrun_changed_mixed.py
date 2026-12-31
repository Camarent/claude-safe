import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from tests.support.tmpdirs import tracked_mkdtemp

BODY = "def test_x():\n    assert True\n"
GIT_USER = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
BASE = ["tests/test_base.py"]
TEST_LINE = "Test: true\n"
TWO = {"*.py": "pytest {files}", "web/*.ts": "npx vitest run {files}"}


def repo(test_line, changed):
    """A git repo: a base commit holding BASE and the brief, then a commit adding CHANGED. Removed when the test ends."""
    d = tracked_mkdtemp()
    os.makedirs(f"{d}/.work/s")
    with open(f"{d}/.work/s/t1.md", "w") as f:
        f.write("# t\n" + test_line)
    subprocess.run(["git", "init", "-q"], cwd=d, check=True, capture_output=True)
    _write(d, BASE)
    _commit(d, "base")
    _write(d, changed)
    _commit(d, "task")
    return d


def _write(d, paths):
    for path in paths:
        full = os.path.join(d, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(BODY)


def _commit(d, message):
    subprocess.run(["git", "add", "-A"], cwd=d, check=True, capture_output=True)
    subprocess.run(["git", *GIT_USER, "commit", "-q", "-m", message], cwd=d, check=True, capture_output=True)


class TestMixedChangedTestRunners(unittest.TestCase):
    """A project with two languages: each changed test file runs with the command of its pattern."""

    PY_A = "tests/test_a.py"
    PY_C = "tests/test_c.py"
    TS_B = "web/b.test.ts"

    def run_case(self, cmd, changed, red=(), exits=()):
        """RED: the runner words that exit 1."""
        d = repo(TEST_LINE, changed)
        with open(f"{d}/pipeline.json", "w") as f:
            json.dump({"affected_test_cmd": cmd, "affected_test_empty_exits": list(exits)}, f)
        calls = []

        def runner(argv, **_kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 1 if any(w in argv for w in red) else 0, "", "")

        verdict, note = testrun.run("s", "t1", d, runner=runner, scan=lambda *_a: [], diff_fn=lambda *_a: "")
        return verdict, note, calls[1:]

    def test_each_file_runs_with_the_command_of_its_pattern(self):
        verdict, note, calls = self.run_case(TWO, [self.PY_A, self.PY_C, self.TS_B])
        self.assertEqual((verdict, calls), ("DONE", [["pytest", self.PY_A, self.PY_C], ["npx", "vitest", "run", self.TS_B]]))
        self.assertNotIn("not run", note)

    def test_a_red_file_of_either_language_fails_the_task(self):
        for name in (self.PY_A, self.TS_B):
            with self.subTest(name):
                self.assertEqual(self.run_case(TWO, [self.PY_A, self.TS_B], red=[name])[0], "FAIL")

    def test_a_file_no_pattern_matches_is_listed_and_the_others_run(self):
        verdict, note, calls = self.run_case({"*.py": "pytest {files}"}, [self.PY_A, self.TS_B])
        self.assertEqual((verdict, calls), ("DONE", [["pytest", self.PY_A]]))
        self.assertIn(f"Test files not run: {self.TS_B} (no command takes it)", note)

    def test_one_command_gets_one_call_per_file_type(self):
        _verdict, _note, calls = self.run_case("pytest {files}", [self.PY_A, self.PY_C, self.TS_B])
        self.assertEqual(calls, [["pytest", self.PY_A, self.PY_C], ["pytest", self.TS_B]])

    def test_one_command_that_rejects_a_type_is_red_and_names_the_map(self):
        verdict, note, _calls = self.run_case("pytest {files}", [self.PY_A, self.TS_B], red=[self.TS_B])
        self.assertEqual(verdict, "FAIL")
        self.assertIn("set a map of file pattern to command", note)

    def test_a_red_command_string_names_the_map_with_one_file_type_too_and_a_map_never_does(self):
        for cmd, hinted in (("pytest {files}", True), ({"*": "pytest {files}"}, False)):
            with self.subTest(cmd=cmd):
                verdict, note, _calls = self.run_case(cmd, [self.TS_B], red=[self.TS_B])
                self.assertEqual((verdict, "set a map of file pattern to command" in note), ("FAIL", hinted))

    def test_one_command_that_finds_nothing_in_a_type_lists_its_files(self):
        verdict, note, _calls = self.run_case("pytest {files}", [self.PY_A, self.TS_B], red=[self.TS_B], exits=[1])
        self.assertEqual(verdict, "DONE")
        self.assertIn(f"Test files not run: {self.TS_B} (its command found nothing to run)", note)


if __name__ == "__main__":
    unittest.main()
