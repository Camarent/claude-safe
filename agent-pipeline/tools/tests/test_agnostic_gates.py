"""The gate steps on projects that are not in Python: changed tests, related tests, the final-test rerun, the red base, qrun. A fake runner gives the output of
the real tools; no code branches on a sample."""

import contextlib
import io
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qrun
import testrun
from audit import final_check, taskgates
from pipeline import branches, changed_select, empty_tests, gate_slots, plan_testrun, report_preflight, review_checks, steps_finaltest
from pipeline.configuration import BLOCKED, DONE, FAIL
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

GO_RED = "--- FAIL: {test} (0.00s)\n    a_test.go:9: boom\nFAIL\nFAIL\texample.com/m/{pkg}\t0.002s\nFAIL\n"
GO_MOD = {"go.mod": "module example.com/m\n\ngo 1.27\n"}
GO_NONE = "ok  \texample.com/m/a\t0.001s [no tests to run]\n"
CARGO_RED = "failures:\n    {test}\n\ntest result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out\n\nerror: test failed, to rerun pass `--test {target}`\nerror: 1 target failed:\n    `--test {target}`\n"
JEST_RED = "FAIL web/a.test.ts\n  ● {test}\n\n    boom\n\n"
SLOTS = gate_slots.Slots(1, None)


class Repo(unittest.TestCase):
    """A git repo; `commands` holds the commands the fake runner got, `answers` its (part of the command, exit, output) rows."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        git(self.d, "init", "-q", "-b", "master")
        self.commands: list[str] = []
        self.answers: list[tuple[str, int, str]] = []

    def write(self, files):
        for path, text in files.items():
            full = os.path.join(self.d, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(text)

    def commit(self, files):
        self.write(files)
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "--allow-empty", "-m", "x")
        return git(self.d, "rev-parse", "HEAD")

    def answer(self, cmd):
        self.commands.append(cmd)
        return next(((code, out) for part, code, out in self.answers if part in cmd), (0, "ok\n"))


class ChangedTestsTest(Repo):
    def changed(self, line, files, setting=None):
        """-> (red verdict or None, notes) of the changed-test run for the Test LINE after FILES changed."""
        self.write({"pipeline.json": json.dumps({"affected_test_cmd": setting} if setting else {})})
        base = self.commit({**GO_MOD, "Cargo.toml": '[package]\nname = "demo"\n', "README.md": "x\n"})
        self.commit(files)

        def runner(argv, **_kw):
            code, out = self.answer(" ".join(argv))
            return SimpleNamespace(returncode=code, stdout=out, stderr="")

        with mock.patch.object(testrun, "job_base", return_value=base):
            return testrun._changed_tests(self.d, self.d, "s", [line], runner, SLOTS)

    def test_the_name_filter_of_the_test_line_is_dropped(self):  # A1
        red, _ = self.changed("go test ./a -run TestOld", {"b/b_test.go": "package b\n"})
        self.assertEqual((red, self.commands), (None, ["go test ./b"]))
        self.commands.clear()
        red, _ = self.changed("npx vitest run src/a.test.ts -t old", {"src/b.test.ts": "x\n"})
        self.assertEqual((red, self.commands), (None, ["npx vitest run src/b.test.ts"]))

    def test_a_changed_file_in_the_filtered_package_runs_whole(self):  # B3
        self.changed("go test ./a -run TestOld", {"a/b_test.go": "package a\n"})
        self.assertEqual(self.commands, ["go test ./a"])

    def test_a_red_rust_target_is_run_and_reported(self):  # B3
        self.answers = [("--test it", 101, CARGO_RED.format(test="it", target="it"))]
        red, _ = self.changed("cargo test --lib", {"tests/it.rs": "#[test]\nfn it() { panic!() }\n"})
        self.assertEqual(self.commands, ["cargo test --test it"])
        assert red is not None
        self.assertEqual(red[0], FAIL)

    def test_a_test_file_no_rule_reads_is_named_not_passed_in_silence(self):
        red, notes = self.changed("make test", {"test/StoreSpec.scala": "x\n"})
        self.assertIsNone(red)
        self.assertIn("NOT CHECKED", "\n".join(notes))
        self.assertIn("test/StoreSpec.scala", "\n".join(notes))

    def test_a_test_line_whose_filter_matches_nothing_is_red(self):
        red = testrun._run_line(self.d, "go test ./a -run Nope", lambda *_a, **_k: SimpleNamespace(returncode=0, stdout=GO_NONE, stderr=""), SLOTS)
        assert red is not None
        self.assertEqual(red[0], FAIL)

    def test_a_ctest_line_never_runs_a_source_file_as_a_program(self):
        _, notes = self.changed("ctest --test-dir build -R old", {"tests/new_test.cpp": "int main() {}\n"})
        self.assertEqual(self.commands, [])
        self.assertIn("left to the phase gate: tests/new_test.cpp", "\n".join(notes))

    def test_a_missing_package_is_the_environment_unless_the_change_imports_it(self):  # B7
        self.commit(GO_MOD)
        self.commit({"a.go": "package m\n"})
        p = SimpleNamespace(returncode=1, stdout="", stderr="a.go:3:8: no required module provides package github.com/x/y; to add it:\n")
        self.assertEqual(changed_select.red_verdict(self.d, "go test ./...", p)[0], BLOCKED)
        self.write({"a.go": 'package m\n\nimport "github.com/x/y"\n'})
        self.assertEqual(changed_select.red_verdict(self.d, "go test ./...", p)[0], FAIL)


class RelatedTestsTest(Repo):
    def check(self, cmd, files, base_files=None):
        base = self.commit({**GO_MOD, "Cargo.toml": '[package]\nname = "demo"\n', **(base_files or {})})
        self.commit(files)
        self.job = True

        def runner(line, cwd):
            place = "job:" if os.path.samefile(cwd, self.d) else "base:"
            return self.answer(f"{place} {line}")

        return review_checks.check_tests(self.d, base, cmd, ".", runner=runner)

    def test_a_changed_test_of_each_language_runs(self):  # A5
        for cmd, path, part in (
            ("go test {files}", "a/a_test.go", "go test ./a"),
            ("cargo test {files}", "tests/it.rs", "cargo test --test it"),
            ("npx jest {files}", "web/a.test.ts", "web/a.test.ts"),
        ):
            with self.subTest(cmd):
                self.commands.clear()
                self.assertTrue(self.check(cmd, {path: f"// {cmd}\n"})[0])
                self.assertIn(part, self.commands[0])

    def test_a_red_the_base_has_too_does_not_block(self):  # A3
        for cmd, path, red in (
            ("npx jest {files}", "web/a.test.ts", JEST_RED.format(test="old")),
            ("go test {files}", "a/a_test.go", GO_RED.format(test="TestOld", pkg="a")),
            ("cargo test {files}", "tests/it.rs", CARGO_RED.format(test="old", target="it")),
        ):
            with self.subTest(cmd):
                self.answers = [("", 1, red)]
                self.assertTrue(self.check(cmd, {path: f"// {cmd} new\n"}, {path: "// old\n"})[0])

    def test_a_new_failure_in_a_file_that_was_red_already_blocks(self):
        red = JEST_RED.format(test="old")
        self.answers = [("job:", 1, red + "  ● new\n\n    boom\n"), ("base:", 1, red)]
        passed, text = self.check("npx jest {files}", {"web/a.test.ts": "// new\n"}, {"web/a.test.ts": "// old\n"})
        self.assertFalse(passed)
        self.assertIn("web/a.test.ts new", text)

    def test_a_red_ctest_program_is_found_by_its_name_and_a_hidden_second_failure_is_named(self):
        red = "The following tests FAILED:\n\t  1 - store_test (Failed)\nErrors while running CTest\n"
        self.answers = [("job:", 8, red), ("base:", 8, red)]
        files = {"tests/store_test.cpp": "// new\n"}, {"tests/store_test.cpp": "// old\n"}
        passed, text = self.check("ctest --test-dir build -R {files}", *files)
        self.assertTrue(passed)
        self.assertRegex(text, r"NOT CHECKED: tests/store_test\.cpp is red on .* a second failure")
        self.answers[1] = ("base:", 8, red.replace("(Failed)", "(Not Run)"))  # not built: no proof
        self.assertFalse(self.check("ctest --test-dir build -R {files}", {"tests/store_test.cpp": "// newer\n"})[0])

    def test_a_base_that_does_not_build_proves_nothing(self):
        self.answers = [
            ("job:", 1, GO_RED.format(test="TestNew", pkg="a")),
            ("base:", 1, "a/a.go:3: undefined: X\nFAIL\texample.com/m/a [build failed]\nFAIL\n"),
        ]
        self.assertFalse(self.check("go test {files}", {"a/a_test.go": "package a // new\n"}, {"a/a_test.go": "package a\n"})[0])

    def test_the_base_worktree_is_set_up_as_a_job_worktree_is(self):  # node_modules, a C++ build
        base = self.commit({"web/a.test.ts": "// old\n"})
        self.commit({"web/a.test.ts": "// new\n"})
        self.write({"pipeline.json": json.dumps({"worktree_setup": ["touch ready"]})})

        def runner(_line, cwd):
            in_base = not os.path.samefile(cwd, self.d)
            return (1, JEST_RED.format(test="old")) if not in_base or os.path.exists(os.path.join(cwd, "ready")) else (127, "jest: not found")

        prepare = review_checks._preparer(self.d, "s")
        self.assertTrue(review_checks.check_tests(self.d, base, "npx jest {files}", ".", runner=runner, prepare=prepare)[0])
        self.assertFalse(review_checks.check_tests(self.d, base, "npx jest {files}", ".", runner=runner)[0])

    def test_what_did_not_run_is_named(self):
        passed, text = self.check("go test {files}", {"web/a.test.ts": "x\n", "test/StoreSpec.scala": "x\n", "a/a.go": "package a\n"})
        self.assertTrue(passed)
        for path in ("web/a.test.ts", "test/StoreSpec.scala", "a/a.go"):
            self.assertRegex(text, rf"NOT CHECKED: .*{path}")


class FinalTestTest(Repo):
    def triage(self, out, cmd="go test {files}", answers=()):
        self.answers = list(answers)

        def runner(argv, cwd, **_kw):
            code, text = self.answer(argv[-1])
            return SimpleNamespace(returncode=code, stdout=text, stderr="")

        text = final_check.report([("suite", 1, 3, out)], gates={"suite": "suite"})
        return steps_finaltest.triage({"final_files_cmd": cmd}, self.d, {}, text, "", runner=runner)

    def test_a_flaky_package_target_or_file_is_rerun_alone(self):  # A13
        self.commit(GO_MOD)
        for cmd, out, line in (
            ("go test {files}", GO_RED.format(test="TestOld", pkg="a"), "go test example.com/m/a"),
            ("cargo test {files}", CARGO_RED.format(test="old", target="it"), "cargo test --test it"),
            ("npx jest {files}", JEST_RED.format(test="old"), "npx jest web/a.test.ts"),
        ):
            with self.subTest(cmd):
                self.commands.clear()
                self.assertEqual(self.triage(out, cmd)[0], DONE)
                self.assertEqual(self.commands, [line])

    def test_a_failure_without_a_place_or_an_early_end_is_never_flaky(self):
        self.commit(GO_MOD)
        for out in ("[  FAILED  ] Store.Old\n", GO_RED.format(test="TestOld", pkg="a") + "panic: boom\n", "src/a.cpp:3: error\n"):
            with self.subTest(out):
                self.commands.clear()
                self.assertEqual((self.triage(out)[0], self.commands), (FAIL, []))

    def test_a_green_rerun_that_held_no_test_is_not_flaky(self):
        self.commit(GO_MOD)
        self.assertEqual(self.triage(GO_RED.format(test="TestOld", pkg="a"), answers=[("go test", 0, GO_NONE)])[0], FAIL)


class RedBaseTest(Repo):
    def test_the_solo_rerun_and_the_known_red_read_go_names(self):  # B5
        red = GO_RED.format(test="TestOld", pkg="a")
        bad = [("go test ./...", 1, 2, red)]
        with mock.patch.object(final_check, "run_all", side_effect=lambda cmds, *_a, **_k: [(cmds[0], 0, 1, self.answer(cmds[0])[1])]):
            solo = branches._solo_rerun({"preflight_solo_rerun": "go test {files}"}, self.d, {}, bad)
        self.assertEqual((solo, self.commands), ({"example.com/m/a TestOld": True}, ["go test example.com/m/a"]))
        self.assertTrue(branches._known_red_ids(bad, ["example.com/m/a TestOld"], {}))
        self.assertIsNone(branches._known_red_ids([("t", 1, 2, red + GO_RED.format(test="TestNew", pkg="b"))], ["example.com/m/a TestOld"], {}))

    def test_a_test_line_red_on_the_base_is_refused(self):  # B5
        self.commit({**GO_MOD, "a/a_test.go": "package a\n"})
        red = GO_RED.format(test="TestOld", pkg="a")
        self.assertIn("TestOld", plan_testrun.judge("task-1", "go test ./a", 1, red, wt=self.d))
        self.assertEqual(plan_testrun.judge("task-1", "go test ./a", 1, red, wt=self.d, done="TestOld passes"), "")
        build = "FAIL\texample.com/m/a [build failed]\nFAIL\n"
        self.assertEqual(plan_testrun.judge("task-1", "go test ./a", 1, build, wt=self.d), "")

    def test_a_gate_red_in_one_package_runs_that_package_alone(self):  # B5
        red = GO_RED.format(test="TestOld", pkg="a")
        self.assertEqual(taskgates._collision("go test -race ./...", red), ("example.com/m/a", "go test -race example.com/m/a"))
        self.assertEqual(taskgates._collision("go test ./...", red + GO_RED.format(test="TestNew", pkg="b")), ("", ""))


class QrunTest(unittest.TestCase):
    def report(self, text, *argv):
        return qrun._report_ok(text.splitlines(), None, "/log", list(argv))

    def test_a_filter_that_matches_nothing_is_no_pass(self):  # B2
        self.assertEqual(self.report(GO_NONE, "go", "test", "./...", "-run", "Nope")[1], 3)
        node = "✔ a.test.mjs (40.1ms)\nℹ tests 1\nℹ pass 1\n"
        self.assertEqual(self.report(node, "node", "--test", "--test-name-pattern", "Nope")[1], 3)

    def test_a_run_without_a_filter_passes_with_a_note(self):
        lines, code = self.report(GO_NONE, "go", "test", "./...")
        self.assertEqual(code, 0)
        self.assertIn("no test ran", lines[0])


class TestQualityTest(Repo):
    def test_a_changed_test_of_any_language_needs_a_mutation(self):  # B6
        for path in ("web/a.test.ts", "a/a_test.go", "tests/it.rs", "tests/store_test.cpp"):
            self.assertEqual(len(report_preflight.check("works", "done", [path])), 1, path)

    def test_test_files_the_python_checks_do_not_read_are_named(self):  # B6
        self.commit(GO_MOD)
        self.write({"a/a_test.go": "package a\n"})
        git(self.d, "add", "-A")
        with contextlib.redirect_stdout(io.StringIO()):
            found, note = empty_tests.empty_test_findings(self.d, self.d, git(self.d, "diff", "--cached"))
        self.assertEqual(found, "")
        self.assertRegex(note, r"NOT CHECKED: 1 .*a/a_test\.go")


if __name__ == "__main__":
    unittest.main()
