import json
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from pipeline import briefs, gate_record
from pipeline.configuration.errors import ConfigError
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

    def run_case(self, test_line, base, changed=(), deleted=(), red_name="", cfg=CFG, local=None, red_code=1):
        """LOCAL: settings only pipeline.local.json may hold. RED_CODE: the exit code of a run that names RED_NAME."""
        d = repo(test_line, base, changed, deleted)
        if local:
            with open(os.path.join(d, "pipeline.local.json"), "w") as f:
                f.write(json.dumps(local))
        if cfg:
            with open(os.path.join(d, "pipeline.json"), "w") as f:
                f.write(cfg)
        calls = []

        def runner(argv, **_kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, red_code if red_name and red_name in argv else 0, "", "")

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

    def test_a_changed_test_a_test_line_names_does_not_run_again_and_is_not_listed(self):
        for cfg in (self.CFG, ""):
            for test_line in (f"Test: runtests {self.LISTED}\n", "Test: runtests test_listed.py\n"):
                with self.subTest(cfg=cfg, test_line=test_line):
                    verdict, note, calls = self.run_case(test_line, [self.NEW], [self.LISTED], cfg=cfg)
                    self.assertEqual((verdict, len(calls)), ("DONE", 1))
                    self.assertNotIn("not run", note)

    FILTERS = (
        f"runtests {LISTED}::test_x",
        f"runtests -k test_x {LISTED}",
        f"runtests -ktest_x {LISTED}",
        f"runtests {LISTED} -q --deselect {LISTED}::test_y",
        f"runtests {LISTED} --deselect={LISTED}::test_y",
    )

    def test_a_changed_test_a_test_line_may_filter_runs_in_full_with_the_project_command(self):
        for line in self.FILTERS:
            with self.subTest(line):
                verdict, note, calls = self.run_case(f"Test: {line}\n", [self.NEW], [self.LISTED], cfg=json.dumps({"affected_test_cmd": "runtests -q {files}"}))
                self.assertEqual((verdict, calls[1:]), ("DONE", [["runtests", "-q", self.LISTED]]))
                self.assertNotIn("not run", note)

    def test_a_changed_test_a_test_line_may_filter_is_listed_when_no_command_takes_it(self):
        listed = f"{self.LISTED} (no command takes it; a Test line runs only some of its tests, picked by name or by marker)"
        for line in self.FILTERS:
            with self.subTest(line):
                verdict, note, calls = self.run_case(f"Test: {line}\n", [self.NEW], [self.LISTED], cfg="")
                self.assertEqual((verdict, len(calls)), ("DONE", 1))
                self.assertIn(listed, note)

    def test_a_changed_test_a_marker_line_names_runs_again_without_the_marker(self):
        verdict, note, calls = self.run_case(f"Test: python -m pytest -m browser {self.LISTED}\n", [self.NEW], [self.LISTED])
        self.assertEqual((verdict, calls[1:]), ("DONE", [["runtests", self.LISTED]]))
        self.assertNotIn("not run", note)

    def test_a_changed_unmarked_test_named_beside_a_wrapped_marker_runs_again_and_a_red_rerun_fails(self):
        marked = "tests/test_marked.py"
        verdict, note, calls = self.run_case(f"Test: cs-qrun -- pytest -m browser {marked} {self.LISTED}\n", [self.NEW], [self.LISTED], red_name="runtests")
        self.assertEqual((verdict, calls[1:]), ("FAIL", [["runtests", self.LISTED]]))
        self.assertIn(self.LISTED, note)

    def test_a_changed_test_no_test_line_names_runs_without_the_marker_of_another_line(self):
        verdict, note, calls = self.run_case(f"Test: python -m pytest -m browser {self.NEW}\n", [self.NEW], [self.LISTED])
        self.assertEqual((verdict, calls[1:]), ("DONE", [["runtests", self.LISTED]]))
        self.assertNotIn("not run", note)

    def test_a_module_flag_or_an_empty_marker_is_a_full_run_of_the_changed_test(self):
        for line in (f"Test: python -m pytest {self.LISTED}\n", f'Test: python -m pytest -m "" {self.LISTED}\n'):
            with self.subTest(line):
                verdict, _note, calls = self.run_case(line, [self.NEW], [self.LISTED])
                self.assertEqual((verdict, len(calls)), ("DONE", 1))

    def test_a_changed_test_that_also_ran_in_full_does_not_run_again(self):
        for more, runs in ((f"Test: runtests {self.LISTED}\n", 2), (f"Affected tests: {self.LISTED}\n", 2)):
            with self.subTest(more):
                verdict, note, calls = self.run_case(f"Test: runtests {self.LISTED} -k x\n{more}", [self.NEW], [self.LISTED])
                self.assertEqual((verdict, len(calls)), ("DONE", runs))
                self.assertNotIn("not run", note)

    MAPPED_CMD = "cs-qrun -- .venv/bin/python -m pytest -q {files}"
    MAPPED = json.dumps(
        {"affected_test_cmd": {"tests/browser/test_*.py": 'cs-qrun -- .venv/bin/python -c \'run("-m", "browser")\' {files}', "tests/*.py": MAPPED_CMD}}
    )

    def test_a_line_with_any_other_option_is_trusted(self):
        browser = "tests/browser/test_page.py"
        options = ("-q", "", "-x", "-v", "-n 4", "--timeout 60", "--maxfail=1", "--ci")  # `-m` is a marker line, see the marker cases
        lines = [f"cs-qrun -- .venv/bin/pytest {option} {{f}}" for option in options]
        for cfg in (self.MAPPED, ""):
            for line in [*lines, "runtests {f} -m browser", "npx jest --ci {f}"]:
                for path in (self.LISTED, browser):
                    with self.subTest(line=line, path=path, cfg=cfg):
                        verdict, note, calls = self.run_case(f"Test: {line.format(f=path)}\n", [self.NEW], [path], cfg=cfg)
                        self.assertEqual((verdict, len(calls)), ("DONE", 1))
                        self.assertNotIn("not run", note)

    def test_a_file_named_whole_beside_a_node_id_of_another_does_not_run_again(self):
        _verdict, _note, calls = self.run_case(f"Test: runtests {self.LISTED}::test_x {self.NEW}\n", ["a.txt"], [self.LISTED, self.NEW])
        self.assertEqual(calls[1:], [["runtests", self.LISTED]])

    def test_a_full_run_already_green_on_the_identical_tree_is_skipped(self):
        for rc, runs in ((0, 1), (1, 2)):
            with self.subTest(rc=rc):
                d = repo(f"Test: runtests {self.LISTED}::test_x\n", [self.NEW], [self.LISTED])
                with open(os.path.join(d, "pipeline.json"), "w") as f:
                    f.write(self.CFG)
                git(d, "add", "-A")
                gate_record.record(d, ["runtests", self.LISTED], rc)
                runner = mock.Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
                verdict, note = testrun.run("s", "t1", d, runner=runner, scan=lambda *_a: [], diff_fn=lambda *_a: "")
                self.assertEqual((verdict, runner.call_count), ("DONE", runs))
                self.assertEqual(f"skipped runtests {self.LISTED}: identical passed tree" in note, rc == 0)

    def test_the_reviewer_is_told_only_of_a_changed_test_that_did_not_run_in_full(self):
        for cfg, names, told in ((self.MAPPED, "", False), ("", "", False), (self.MAPPED, "::test_x", False), ("", "::test_x", True)):
            with self.subTest(cfg=cfg, names=names):
                d = repo(f"Test: cs-qrun -- .venv/bin/pytest -q {self.LISTED}{names}\n", [self.NEW], [self.LISTED])
                if cfg:
                    with open(os.path.join(d, "pipeline.json"), "w") as f:
                        f.write(cfg)
                self.assertEqual(
                    testrun.run(
                        "s", "t1", d, runner=lambda argv, **_kw: subprocess.CompletedProcess(argv, 0, "", ""), scan=lambda *_a: [], diff_fn=lambda *_a: ""
                    )[0],
                    "DONE",
                )
                note = briefs.unrun_tests_note(SimpleNamespace(dir=d, stage="s", orch_events=[]), {"id": "t1"})
                self.assertEqual(self.LISTED in note, told)

    def test_a_red_test_a_filter_left_out_fails_the_task(self):
        line = f"Test: runtests {self.LISTED}::test_x\n"
        self.assertEqual(self.run_case(line, [self.NEW], [self.LISTED], red_name=self.LISTED)[0], "FAIL")

    def test_a_file_of_another_folder_with_the_same_name_still_runs(self):
        _verdict, _note, calls = self.run_case("Test: runtests a/test_x.py\n", ["a/test_x.py"], ["b/test_x.py"])
        self.assertEqual(calls[1:], [["runtests", "b/test_x.py"]])

    def test_a_command_that_takes_no_file_names_runs_and_its_files_are_listed(self):
        verdict, note, calls = self.run_case("Test: true\n", [self.LISTED], [self.NEW], cfg=json.dumps({"affected_test_cmd": "runtests all"}))
        self.assertEqual((verdict, calls[1:]), ("DONE", [["runtests", "all"]]))
        self.assertIn(f"Test files not run: {self.NEW} (its command ran, but takes no file names)", note)

    def test_an_affected_test_of_any_language_runs_with_its_pattern(self):
        for name, cmd in (("web/b.test.js", "node {files}"), ("tests/cut.rs", {"tests/*.rs": "node {files}"})):
            with self.subTest(name):
                test_line = f"Test: true\nAffected tests: {name}\n"
                verdict, _note, calls = self.run_case(test_line, [name], ["x.txt"], red_name=name, cfg=json.dumps({"affected_test_cmd": cmd}))
                self.assertEqual((verdict, calls[1:]), ("FAIL", [["node", name]]))

    def test_a_runner_that_is_not_installed_lists_its_files_but_a_test_line_is_blocked(self):
        cfg = json.dumps({"affected_test_cmd": "no-such-runner-x {files}"})
        for test_line, want in (("Test: true\n", "DONE"), ("Test: no-such-runner-x\n", "BLOCKED")):
            with self.subTest(test_line):
                d = repo(test_line, [self.LISTED], [self.NEW])
                with open(os.path.join(d, "pipeline.json"), "w") as f:
                    f.write(cfg)
                verdict, note = testrun.run("s", "t1", d, scan=lambda *_a: [], diff_fn=lambda *_a: "")
                self.assertEqual(verdict, want)
                self.assertEqual(f"{self.NEW} (the runner of its command is not installed)" in note, want == "DONE")

    def test_a_wrong_setting_is_named_before_any_run(self):
        with self.assertRaisesRegex(ConfigError, "changed_tests_max"):
            self.run_case("Test: true\n", [self.LISTED], [self.NEW], local={"changed_tests_max": "5"})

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
                cfg = json.dumps({"affected_test_cmd": "runtests {files}"})
                verdict, note, calls = self.run_case("Test: true\n", [self.LISTED], names, cfg=cfg, local=extra)
                self.assertEqual((verdict, calls[1][1:]), ("DONE", names[:ran]))
                self.assertIn(f"{names[21]} (over the limit of {ran} files)", note)

    def test_an_exit_that_says_no_test_ran_is_listed_not_red(self):
        cfg = json.dumps({"affected_test_cmd": "runtests {files}"})
        for code, want in ((5, "DONE"), (1, "FAIL")):  # 5: what a runner of Python tests gives when it found none
            with self.subTest(code=code):
                verdict, note, _calls = self.run_case("Test: true\n", [self.LISTED], [self.NEW], red_name=self.NEW, cfg=cfg, red_code=code)
                self.assertEqual(verdict, want)
                self.assertIn(self.NEW, note)

    def test_that_exit_is_red_when_one_file_of_the_run_gives_it_another_meaning(self):
        cfg = json.dumps({"affected_test_cmd": {"*": "runtests {files}"}})
        names = [self.NEW, "web/page.test.js"]
        verdict, _note, calls = self.run_case("Test: true\n", [self.LISTED], names, red_name=self.NEW, cfg=cfg, red_code=5)
        self.assertEqual((verdict, sorted(calls[-1][1:])), ("FAIL", names))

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
