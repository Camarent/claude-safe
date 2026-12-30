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


def box(test_lines):
    """A job folder with the task brief holding TEST_LINES; removed when the test ends."""
    d = tracked_mkdtemp()
    os.makedirs(f"{d}/.work/s")
    with open(f"{d}/.work/s/t1.md", "w") as f:
        f.write("# t\n" + test_lines)
    return d


def git(d, *args):
    subprocess.run(["git", *args], cwd=d, check=True, capture_output=True)


def write_files(d, files):
    for path in files:
        full = os.path.join(d, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(BODY)


def repo(test_line, base, changed=(), deleted=()):
    """A git repo whose first commit holds BASE (and the brief) and whose second commit changes CHANGED and deletes DELETED."""
    d = box(test_line)
    git(d, "init", "-q")
    write_files(d, base)
    git(d, "add", "-A")
    git(d, *GIT_USER, "commit", "-q", "-m", "base")
    for path in deleted:
        os.remove(os.path.join(d, path))
    write_files(d, changed)
    git(d, "add", "-A")
    git(d, *GIT_USER, "commit", "-q", "-m", "task")
    return d


class TestChangedTestFiles(unittest.TestCase):
    LISTED = "tests/test_listed.py"
    NEW = "tests/test_guard.py"

    def run_case(self, test_line, base, changed=(), deleted=(), red_name="", cfg=""):
        d = repo(test_line, base, changed, deleted)
        if cfg:
            with open(os.path.join(d, "pipeline.json"), "w") as f:
                f.write(cfg)
        calls = []

        def runner(argv, **_kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 1 if red_name and red_name in argv else 0, "", "")

        verdict, note = testrun.run("s", "t1", d, runner=runner, scan=lambda *_a: [], diff_fn=lambda *_a: "")
        return verdict, note, calls

    def test_unlisted_changed_test_runs_with_the_test_line_runner(self):
        verdict, _note, calls = self.run_case("Test: scripts/dev.sh test test_listed.py\n", [self.LISTED], [self.NEW])
        self.assertEqual(verdict, "DONE")
        self.assertIn(["scripts/dev.sh", "test", "test_guard.py"], calls)

    def test_red_unlisted_changed_test_fails_the_gate(self):
        verdict, note, _calls = self.run_case("Test: scripts/dev.sh test test_listed.py\n", [self.LISTED], [self.NEW], red_name="test_guard.py")
        self.assertEqual(verdict, "FAIL")
        self.assertIn("test_guard.py", note)

    def test_listed_changed_test_is_not_run_twice(self):
        _verdict, _note, calls = self.run_case("Test: scripts/dev.sh test test_listed.py\n", [self.NEW], [self.LISTED])
        self.assertEqual(len(calls), 1)

    def test_deleted_test_file_is_not_run(self):
        _verdict, _note, calls = self.run_case(
            "Test: scripts/dev.sh test test_listed.py\n", [self.LISTED, self.NEW], deleted=[self.NEW], red_name="test_guard.py"
        )
        self.assertEqual(len(calls), 1)

    def test_helper_and_conftest_are_not_run(self):
        _verdict, _note, calls = self.run_case(
            "Test: scripts/dev.sh test test_listed.py\n", [self.LISTED], ["tests/conftest.py", "tests/helper_tools.py"], red_name="conftest.py"
        )
        self.assertEqual(len(calls), 1)

    def test_source_module_named_like_a_test_is_not_run(self):
        _verdict, _note, calls = self.run_case(
            "Test: scripts/dev.sh test test_listed.py\n", [self.LISTED], ["agent-pipeline/tools/pipeline/phases_test.py"], red_name="phases_test.py"
        )
        self.assertEqual(len(calls), 1)

    def test_path_selector_runner_gets_the_path(self):
        verdict, _note, calls = self.run_case("Test: pytest tests/test_listed.py\n", [self.LISTED], [self.NEW])
        self.assertEqual(verdict, "DONE")
        self.assertIn(["pytest", self.NEW], calls)

    def test_runner_without_file_selector_adds_note_only(self):
        verdict, note, calls = self.run_case("Test: true\n", [self.LISTED], [self.NEW], red_name="test_guard.py")
        self.assertEqual(verdict, "DONE")
        self.assertEqual(len(calls), 1)
        self.assertIn("not run", note)

    def test_bash_c_test_line_is_never_the_changed_test_runner(self):
        verdict, note, calls = self.run_case(
            "Test: cs-qrun -- bash -c 'scripts/dev.sh test' test_listed.py\n", [self.LISTED], [self.NEW], red_name="test_guard.py"
        )
        self.assertEqual(verdict, "DONE")
        self.assertEqual(len(calls), 1)
        self.assertFalse(any("test_guard.py" in argv for argv in calls))
        self.assertIn("not run", note)

    def test_bash_combined_flag_test_line_is_never_the_changed_test_runner(self):
        verdict, note, calls = self.run_case(
            "Test: cs-qrun -- bash -lc 'scripts/dev.sh test' test_listed.py\n", [self.LISTED], [self.NEW], red_name="test_guard.py"
        )
        self.assertEqual(verdict, "DONE")
        self.assertEqual(len(calls), 1)
        self.assertFalse(any("test_guard.py" in argv for argv in calls))
        self.assertIn("not run", note)

    def test_bash_c_with_options_between_is_never_the_changed_test_runner(self):
        for test_line in ("Test: cs-qrun -- bash -e -c 'exit 0' test_listed.py\n", "Test: cs-qrun -- sh -x -c 'exit 0' test_listed.py\n"):
            with self.subTest(test_line=test_line):
                verdict, note, calls = self.run_case(test_line, [self.LISTED], [self.NEW], red_name="test_guard.py")
                self.assertEqual(verdict, "DONE")
                self.assertEqual(len(calls), 1)
                self.assertFalse(any("test_guard.py" in argv for argv in calls))
                self.assertIn("not run", note)

    def test_no_runner_runs_changed_files_through_affected_test_cmd(self):
        d = repo("Test: true\n", [self.LISTED], [self.NEW])
        with open(os.path.join(d, "pipeline.json"), "w") as f:
            json.dump({"affected_test_cmd": "ptest {files}"}, f)
        calls = []

        def runner(argv, **_kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")

        verdict, note = testrun.run("s", "t1", d, runner=runner, scan=lambda *_a: [], diff_fn=lambda *_a: "")
        self.assertEqual(verdict, "DONE")
        self.assertIn(["ptest", self.NEW], calls)
        self.assertIn("affected_test_cmd", note)

    def test_no_runner_and_no_affected_test_cmd_only_notes(self):
        verdict, note, calls = self.run_case("Test: true\n", [self.LISTED], [self.NEW], red_name="test_guard.py")
        self.assertEqual((verdict, len(calls)), ("DONE", 1))
        self.assertIn("changed test file(s) not run, left to the phase gate", note)

    def test_changed_test_under_skipped_dir_is_noted_not_run(self):
        verdict, note, calls = self.run_case(
            "Test: scripts/dev.sh test test_listed.py\n", [self.LISTED], ["node_modules/test_vendor.py"], red_name="test_vendor.py"
        )
        self.assertEqual(verdict, "DONE")
        self.assertEqual(len(calls), 1)
        self.assertIn("node_modules/test_vendor.py", note)

    def test_runner_with_words_after_the_test_file_runs_no_other_test_file(self):
        tails = ("-m browser", "-run TestListed", "-k listed_once", "-klisted_once", "foo", "tests/unit", "--deselect tests/test_guard.py::test_x")
        for tail in tails:
            with self.subTest(tail=tail):
                verdict, note, calls = self.run_case(f"Test: scripts/dev.sh test test_listed.py {tail}\n", [self.LISTED], [self.NEW], red_name="test_guard.py")
                self.assertEqual((verdict, len(calls)), ("DONE", 1))  # the one call is the Test line itself
                self.assertIn(f"left to the phase gate: {self.NEW}", note)

    def test_runner_with_words_after_the_test_file_does_not_fall_back_to_affected_test_cmd(self):
        cfg = json.dumps({"affected_test_cmd": "ptest {files}"})
        _verdict, note, calls = self.run_case("Test: pytest tests/test_listed.py -m browser\n", [self.LISTED], [self.NEW], cfg=cfg)
        self.assertEqual(len(calls), 1)
        self.assertIn(f"left to the phase gate: {self.NEW}", note)

    def test_one_test_line_with_words_after_the_test_file_leaves_the_class_to_the_phase_gate(self):
        lines = ("Test: pytest tests/test_listed.py -m browser\n", "Test: ptest tests/test_listed.py\n")
        for order in (lines, lines[::-1]):
            with self.subTest(order=order):
                _verdict, note, calls = self.run_case("".join(order), [self.LISTED], [self.NEW])
                self.assertEqual(len(calls), 2)  # the Test lines themselves
                self.assertIn(f"left to the phase gate: {self.NEW}", note)

    def test_two_test_files_without_trailing_option_give_the_same_command(self):
        _verdict, _note, calls = self.run_case("Test: scripts/dev.sh test test_listed.py test_other.py\n", [self.LISTED], [self.NEW])
        self.assertIn(["scripts/dev.sh", "test", "test_guard.py"], calls)


if __name__ == "__main__":
    unittest.main()
