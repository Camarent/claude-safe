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
    CFG = json.dumps({"affected_test_cmd": "runtests {files}"})

    def run_case(self, test_line, base, changed=(), deleted=(), red_name="", cfg=CFG):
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

    def test_red_unlisted_changed_test_fails_the_gate(self):
        verdict, note, _calls = self.run_case("Test: scripts/dev.sh test test_listed.py\n", [self.LISTED], [self.NEW], red_name=self.NEW)
        self.assertEqual(verdict, "FAIL")
        self.assertIn(self.NEW, note)

    def test_a_name_filter_on_the_test_line_does_not_hide_a_red_changed_test(self):
        cfg = json.dumps({"affected_test_cmd": "go test ./..."})
        verdict, _note, _calls = self.run_case("Test: go test -run TestOld a/a_test.go\n", ["a/a_test.go"], ["a/b_test.go"], red_name="./...", cfg=cfg)
        self.assertEqual(verdict, "FAIL")

    def test_a_changed_test_the_test_line_runner_cannot_run_alone_does_not_block(self):
        for cfg in ("", json.dumps({"affected_test_cmd": "go test ./..."})):
            with self.subTest(cfg=cfg):
                verdict, _note, _calls = self.run_case("Test: go test a/a_test.go\n", ["a/a_test.go"], ["a/b_test.go"], red_name="a/b_test.go", cfg=cfg)
                self.assertEqual(verdict, "DONE")

    def test_without_a_command_the_changed_test_is_listed_not_red(self):
        for cfg in ("", json.dumps({"affected_test_cmd": "bash -c 'runtests {files}'"})):
            with self.subTest(cfg=cfg):
                verdict, note, calls = self.run_case("Test: pytest tests/test_listed.py\n", [self.LISTED], [self.NEW], cfg=cfg)
                self.assertEqual((verdict, len(calls)), ("DONE", 1))
                self.assertIn(f"Test files not run: {self.NEW} (no command takes it)", note)

    def test_a_changed_test_the_test_line_names_runs_too(self):
        verdict, _note, calls = self.run_case("Test: runtests tests/test_listed.py -k other\n", [self.NEW], [self.LISTED])
        self.assertEqual((verdict, calls[1:]), ("DONE", [["runtests", self.LISTED]]))

    def test_a_task_without_a_test_line_runs_its_changed_tests(self):
        self.assertEqual(self.run_case("no lines\n", [self.LISTED], [self.NEW], red_name=self.NEW)[0], "FAIL")
        verdict, note, _calls = self.run_case("no lines\n", [self.LISTED], [self.NEW], cfg="")
        self.assertEqual(verdict, "DONE")
        self.assertIn(testrun.NO_TEST_NOTE, note)
        self.assertIn(self.NEW, note)

    def test_an_affected_test_that_ran_does_not_run_again_as_a_changed_test(self):
        _verdict, _note, calls = self.run_case(f"Test: true\nAffected tests: {self.NEW}\n", [self.LISTED], [self.NEW])
        self.assertEqual(calls[1:], [["runtests", self.NEW]])

    def test_files_over_the_limit_are_listed_not_run(self):
        names = [f"tests/test_n{i:02}.py" for i in range(22)]
        for extra, ran in (({}, 20), ({"changed_tests_max": 2}, 2)):
            with self.subTest(extra=extra):
                cfg = json.dumps({"affected_test_cmd": "runtests {files}", **extra})
                verdict, note, calls = self.run_case("Test: true\n", [self.LISTED], names, cfg=cfg)
                self.assertEqual((verdict, calls[1][1:]), ("DONE", names[:ran]))
                self.assertIn(f"{names[21]} (over the limit of {ran} files)", note)

    def test_a_declared_nothing_to_run_exit_is_listed_not_red(self):
        for exits, want in (([1], "DONE"), ([5], "FAIL")):  # the fake runner exits 1
            with self.subTest(exits=exits):
                cfg = json.dumps({"affected_test_cmd": "runtests {files}", "affected_test_empty_exits": exits})
                verdict, note, _calls = self.run_case("Test: true\n", [self.LISTED], [self.NEW], red_name=self.NEW, cfg=cfg)
                self.assertEqual(verdict, want)
                self.assertIn(self.NEW, note)

    def test_deleted_test_file_is_not_run(self):
        _verdict, _note, calls = self.run_case("Test: scripts/dev.sh test test_listed.py\n", [self.LISTED, self.NEW], deleted=[self.NEW], red_name=self.NEW)
        self.assertEqual(len(calls), 1)

    def test_helper_and_conftest_are_not_run(self):
        _verdict, _note, calls = self.run_case(
            "Test: scripts/dev.sh test test_listed.py\n", [self.LISTED], ["tests/conftest.py", "tests/helper_tools.py"], red_name="tests/conftest.py"
        )
        self.assertEqual(len(calls), 1)

    def test_source_module_named_like_a_test_is_not_run(self):
        _verdict, _note, calls = self.run_case(
            "Test: scripts/dev.sh test test_listed.py\n",
            [self.LISTED],
            ["agent-pipeline/tools/pipeline/phases_test.py"],
            red_name="agent-pipeline/tools/pipeline/phases_test.py",
        )
        self.assertEqual(len(calls), 1)

    def test_changed_test_under_skipped_dir_is_noted_not_run(self):
        verdict, note, calls = self.run_case(
            "Test: scripts/dev.sh test test_listed.py\n", [self.LISTED], ["node_modules/test_vendor.py"], red_name="node_modules/test_vendor.py"
        )
        self.assertEqual(verdict, "DONE")
        self.assertEqual(len(calls), 1)
        self.assertIn("node_modules/test_vendor.py", note)


if __name__ == "__main__":
    unittest.main()
