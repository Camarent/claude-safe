"""The review findings on the language-neutral gates: a red gate is cleared only when every part of its output is known, and a block has a way out. The tag on
each test is the finding (H1 to L6, B10)."""

import contextlib
import io
import json
import os
import shlex
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qrun
import testrun
from audit import final_check, taskgates
from pipeline import branches, dev_fix, gate_source_guards, lang_failures, lang_tests, pr_checks, steps_finaltest
from pipeline.configuration import DONE, FAIL
from tests.support import agnostic as gates
from tests.support.gitrepo import git

NODE_HEAD = "▶ A\n  ✖ works (0.8ms)\n✖ A (1.2ms)\nℹ tests 2\nℹ pass 1\nℹ fail 1\n"
NODE_LIST = "\n✖ failing tests:\n\ntest at web/a.test.mjs:3:19\n✖ works (0.8ms)\n  AssertionError [ERR_ASSERTION]: 1 == 2\n      at Test.run (node:x:1:2)\n"
NODE_RED = NODE_HEAD + NODE_LIST
FLOOR = "ℹ Error: 40.00% line coverage does not meet threshold of 50%.\n"
LINT = "web/b.mjs:1:1: no-undef x\n"
GO_RED = gates.GO_RED.format(test="TestOld", pkg="a")
PANIC = "--- FAIL: TestOld (0.00s)\npanic: boom [recovered]\n\tpanic: boom\n\ngoroutine 7 [running]:\nmain.x()\n\t/w/a_test.go:9 +0x1d\nFAIL\texample.com/m/a\t0.002s\nFAIL\n"


class ClearTest(unittest.TestCase):
    def clear(self, job, base):
        """-> (exit code of the gate after the comparison with a red base, what is new in the job's output)."""
        new: dict[str, str] = {}

        def runner(_argv, **_kw):
            return SimpleNamespace(returncode=1, stdout=base, stderr="")

        res, _ = final_check.clear_base_red([("suite", 1, 1, job)], "/base", {}, runner=runner, base_cmds={"suite"}, new=new)
        return res[0][1], new.get("suite", "")

    def test_a_new_finding_beside_a_known_failed_test_keeps_the_gate_red(self):  # H3
        for base, job, what in (
            (NODE_RED, NODE_RED.replace("\n✖ failing", FLOOR + "\n✖ failing"), "coverage"),
            (NODE_RED, LINT + NODE_RED, "no-undef"),
            ("FAILED tests/test_a.py::test_x - boom\n", "x.py:1:1: F821 undefined\nFAILED tests/test_a.py::test_x - boom\n", "F821"),
            (GO_RED, "a/b.go:3:2: result of Sprintf call not used\n" + GO_RED, "Sprintf"),
        ):
            with self.subTest(what):
                code, why = self.clear(job, base)
                self.assertEqual(code, 1)
                self.assertIn(what, why)
                self.assertEqual(self.clear(base, base), (0, ""))

    def test_the_missed_floor_is_no_test_and_a_lower_coverage_is_worse(self):  # H3
        floor = "FAIL Required test coverage of 90% not reached. Total coverage: {}%\n"
        red = "FAILED tests/test_a.py::test_x\n"
        self.assertEqual(self.clear(red + floor.format(80), red + floor.format(85))[0], 1)
        self.assertEqual(self.clear(red + floor.format(88), red + floor.format(85))[0], 0)
        self.assertEqual(self.clear(red + floor.format(88), red)[0], 1)

    def test_a_new_green_test_and_another_trace_do_not_keep_it_red(self):  # H3: no false block
        more = NODE_RED.replace("ℹ tests 2\nℹ pass 1", "✔ extra (0.1ms)\nℹ tests 3\nℹ pass 2").replace("1 == 2", "7 == 2").replace("0.8ms", "0.3ms")
        pytest_red = (
            "collected 1 item\ntests/test_a.py F [100%]\n=== FAILURES ===\n___ test_x ___\n>  assert f() == 1\nE  assert 2 == 1\n"
            "=== short test summary info ===\nFAILED tests/test_a.py::test_x - assert 2 == 1\n=== 1 failed in 0.02s ===\n"
        )
        pytest_more = (
            pytest_red.replace("1 item", "9 items").replace("py F [", "py F........ [").replace("2 == 1", "3 == 1").replace("1 failed", "1 failed, 8 passed")
        )
        for job, base in ((more, NODE_RED), (pytest_more, pytest_red), (GO_RED.replace("boom", "bang") + "ok  \texample.com/m/b\t0.1s\n", GO_RED)):
            self.assertEqual(self.clear(job, base), (0, ""))

    def test_a_run_that_ends_early_only_in_the_job_is_not_cleared(self):  # H2
        code, why = self.clear(PANIC, GO_RED)
        self.assertEqual(code, 1)
        self.assertIn("panic", why)
        self.assertEqual(self.clear(PANIC, PANIC)[0], 0)

    def test_the_suite_belongs_to_the_name_of_a_test(self):  # M3
        self.assertEqual([f.id for f in lang_failures.failures(NODE_RED)], ["web/a.test.mjs A > works"])
        self.assertEqual(self.clear(NODE_RED.replace("A", "B").replace("Bssert", "Assert"), NODE_RED)[0], 1)
        tap = "# Subtest: A\n    # Subtest: works\n    not ok 1 - works\n      ---\n      location: '/w/a.test.mjs:3:1'\n      ...\n"
        self.assertEqual([f.id for f in lang_failures.failures(tap)], ["/w/a.test.mjs A > works"])

    def test_a_parameter_with_a_space_belongs_to_the_name_of_a_test(self):  # M3
        red = "FAILED tests/test_a.py::test_p[a b] - AssertionError: x[0] - y\nFAILED tests/test_a.py::test_p[a c] - boom\nFAILED tests/test_a.py::test_q - x[1]\n"
        self.assertEqual([f.id.split("::")[1] for f in lang_failures.failures(red)], ["test_p[a b]", "test_p[a c]", "test_q"])
        self.assertEqual(lang_failures.failures("FAIL: test_x (tests.test_a.C.test_x) (i=1)\n")[0].id, "test_x (tests.test_a.C.test_x) (i=1)")

    def test_the_summary_of_jest_does_not_count_failures_twice(self):  # L5
        red = gates.JEST_RED.format(test="old")
        self.assertEqual(self.clear(red + "Summary of all failing tests\n" + red + "Test Suites: 1 failed, 30 passed, 31 total\n", red)[0], 0)


class FlakyTest(gates.Repo):
    def test_a_collision_with_another_finding_needs_the_whole_gate(self):  # H1
        cmd = "node --test --experimental-test-coverage"
        for text, whole, code in ((NODE_RED, 1, 0), (NODE_RED + FLOOR, 1, 1), (NODE_RED + FLOOR, 0, 0)):
            with self.subTest(whole=whole, extra=FLOOR in text):
                calls: list[str] = []

                def runner(argv, whole=whole, calls=calls, **_kw):
                    calls.append(argv[-1])
                    return SimpleNamespace(returncode=0 if "a.test.mjs" in argv[-1] else whole, stdout="", stderr="")

                out, seen = taskgates._collision_reruns({"gate_collision_reruns": 1}, [(cmd, 1, 1, text)], self.d, {}, {"runner": runner}, "r")
                self.assertEqual((out[0][1], seen[0][3]), (code, code == 0))
                self.assertEqual(len(calls), 2 if FLOOR in text else 1)

    def test_the_final_test_is_flaky_only_when_the_whole_gate_is_green_again(self):  # H1
        report = final_check.report([("npm run check", 1, 3, LINT + NODE_RED)], gates={"npm run check": "check"})
        for whole, verdict in ((1, FAIL), (0, DONE)):

            def runner(argv, whole=whole, **_kw):
                return SimpleNamespace(returncode=0 if "a.test.mjs" in argv[-1] else whole, stdout="", stderr="")

            got, why = steps_finaltest.triage({"final_files_cmd": "node --test {files}"}, self.d, {}, report, "", runner=runner)
            self.assertEqual(got, verdict, why)

    def test_a_pr_gate_with_another_finding_does_not_settle_alone(self):  # H1
        green = mock.Mock(return_value=SimpleNamespace(returncode=0, stdout="", stderr=""))
        self.assertFalse(pr_checks._settles_alone(self.d, {"final_files_cmd": "node --test {files}"}, LINT + NODE_RED, green))
        green.assert_not_called()


class CargoTargetTest(gates.Repo):
    MANIFEST = '[package]\nname = "demo"\n[features]\nit = []\n[[test]]\nname = "integration"\npath = "tests/it.rs"\n'
    TEST = "#[test]\nfn new() {}\n"

    def runs(self, manifest, path, line="cargo test"):
        self.commit({"Cargo.toml": manifest, "src/lib.rs": "\n"})
        base = git(self.d, "rev-parse", "HEAD")
        self.commit({path: self.TEST})

        def runner(argv, **_kw):
            code, out = self.answer(" ".join(argv))
            return SimpleNamespace(returncode=code, stdout=out, stderr="")

        with mock.patch.object(testrun, "job_base", return_value=base):
            red, notes = testrun._changed_tests(self.d, self.d, "s", [line], runner, gates.SLOTS)
        return red, self.commands, "\n".join(notes)

    def test_the_target_name_comes_from_the_manifest(self):  # H4
        self.assertEqual(self.runs(self.MANIFEST, "tests/it.rs")[1], ["cargo test --test integration"])
        self.assertTrue(lang_tests.fill("cargo test {files}", ["tests/it.rs"], self.d)[0][0].endswith("--test integration"))

    def test_a_target_whose_feature_is_off_is_left_and_named(self):  # H4
        off = self.MANIFEST + 'required-features = ["it"]\n'
        red, commands, notes = self.runs(off, "tests/it.rs")
        self.assertEqual((red, commands), (None, []))
        self.assertIn("left to the phase gate: tests/it.rs", notes)
        self.assertEqual(lang_tests.fill("cargo test --features it {files}", ["tests/it.rs"], self.d)[1], [])

    def test_a_target_the_runner_does_not_know_is_no_red_of_the_dev(self):  # H4
        self.answers = [("--test it", 101, "error: no test target named `it` in default-run packages\n")]
        red, _, notes = self.runs('[package]\nname = "demo"\n', "tests/it.rs")
        self.assertIsNone(red)
        self.assertRegex(notes, "NOT CHECKED: .*tests/it.rs")
        self.assertNotIn("file(s) run with", notes)

    def test_a_test_behind_a_feature_is_not_reported_as_run(self):  # M1
        self.TEST = '#[cfg(all(test, feature = "it"))]\nmod tests {\n    #[test]\n    fn new() { panic!() }\n}\n'
        _, _, notes = self.runs('[package]\nname = "demo"\n[features]\nit = []\n', "src/lib.rs")
        self.assertRegex(notes, "NOT CHECKED: src/lib.rs: feature `it` is off")
        self.assertNotIn("file(s) run with", notes)
        self.assertEqual(lang_tests.kept_out(self.d, ["src/lib.rs"], ["cargo", "test", "--features=it"]), {})


class NotRunTest(gates.Repo):
    def test_a_go_file_the_build_leaves_out_is_not_reported_as_run(self):  # M1
        def go_list(cmd, **_kw):
            return subprocess.CompletedProcess(cmd, 0, "" if "-tags" in cmd else "it_test.go\n", "")

        self.commit({**gates.GO_MOD, "a/it_test.go": "//go:build integration\n\npackage a\n", "a/b_test.go": "package a\n"})
        files = ["a/it_test.go", "a/b_test.go"]
        out = lang_tests.kept_out(self.d, files, ["go", "test", "./a"], go_list)
        self.assertEqual(out, {"a/it_test.go": "the build constraint `integration` keeps it out"})
        self.assertEqual(lang_tests.kept_out(self.d, files, ["go", "test", "-tags=integration", "./a"], go_list), {})
        with mock.patch.object(testrun, "kept_out", return_value={"a/it_test.go": "left out"}):
            _, notes = self.changed("go test ./b", {"a/it_test.go": "//go:build integration\n\npackage a // new\n"})
        self.assertIn("NOT CHECKED: a/it_test.go: left out", notes)
        self.assertNotIn("file(s) run with", "\n".join(notes))

    def test_a_ctest_name_the_pipeline_guessed_is_no_red_of_the_dev(self):  # M2
        self.answers = [("ctest", 0, "Test project /w/build\nNo tests were found!!!\n")]
        red, notes = self.changed("make check", {"tests/foo_test.cpp": "int main() {}\n"}, "ctest --test-dir build -R {files}")
        self.assertIsNone(red)
        self.assertRegex("\n".join(notes), "NOT CHECKED: .*foo_test.* ran no test")

    def test_a_ctest_run_without_a_build_is_named(self):  # M2
        direct, built = "ctest --test-dir build -R x", "sh -c 'cmake --build build && ctest --test-dir build -R x'"
        self.assertIn("as they were built", lang_tests.kept_out(self.d, ["tests/a_test.cpp"], lang_tests.words_of(direct))["tests/a_test.cpp"])
        self.assertEqual(lang_tests.kept_out(self.d, ["tests/a_test.cpp"], lang_tests.words_of(built)), {})

    def test_a_test_line_of_one_package_does_not_cover_another(self):  # M4
        for package in ("a", "b"):
            self.write({f"packages/{package}/package.json": json.dumps({"name": f"@x/{package}"})})
        for line in (
            "npm test -w packages/a -- src/index.test.js",
            "npm --prefix packages/a test -- src/index.test.js",
            "npm test -w @x/a -- src/index.test.js",
        ):
            with self.subTest(line):
                _, notes = self.changed(line, {f"packages/{p}/src/index.test.js": f"// {line}\n" for p in "ab"})
                self.assertIn("left to the phase gate: packages/b/src/index.test.js", "\n".join(notes))
                self.assertEqual(self.commands, [])

    def test_a_path_that_fits_several_files_is_named(self):  # M4
        _, notes = self.changed("make -C x src/index.test.js", {f"packages/{p}/src/index.test.js": "//\n" for p in "ab"})
        self.assertRegex("\n".join(notes), "NOT CHECKED: packages/b/src/index.test.js: .*several files")

    def test_a_new_test_of_a_workspace_is_named_from_its_package(self):  # M5
        self.write({"packages/a/package.json": '{"name": "a"}'})
        red, _ = self.changed("npm test -w packages/a -- src/index.test.js", {"packages/a/src/new.test.js": "//\n"})
        self.assertEqual((red, self.commands), (None, ["npm test -w packages/a -- src/new.test.js"]))

    def test_a_helper_in_a_tests_folder_is_not_run_and_named(self):  # L4
        _, notes = self.changed(
            "npx vitest run src/a.test.ts", {"src/__tests__/helpers.ts": "export const x = 1\n", "src/__tests__/b.ts": "it('b', () => {})\n"}
        )
        self.assertEqual(self.commands, ["npx vitest run src/__tests__/b.ts"])
        self.assertRegex("\n".join(notes), "NOT CHECKED: .*src/__tests__/helpers.ts")

    def test_a_guard_the_command_cannot_run_is_named(self):  # L6
        self.commit({"guard_test.py": "x\n", "a.test.ts": "//\n"})
        base = self.commit({})
        self.commit({"a.test.ts": "// new\n"})
        cfg = {"source_guard_tests": ["guard_test.py"], "affected_test_cmd": "npx jest {files}"}
        self.assertEqual(gate_source_guards.guard_cmds(cfg, self.d, base), ([], ["guard_test.py"]))


class RelatedTest(gates.Repo):
    def test_the_same_short_name_in_another_suite_is_new(self):  # M3
        both = NODE_HEAD + "▶ B\n  ✖ works (0.1ms)\n✖ B (0.2ms)\n" + NODE_LIST + "\ntest at web/a.test.mjs:9:19\n✖ works (0.1ms)\n"
        self.answers = [("job:", 1, both), ("base:", 1, NODE_RED)]
        passed, text = self.check("node --test {files}", {"web/a.test.mjs": "// new\n"}, {"web/a.test.mjs": "// old\n"})
        self.assertFalse(passed)
        self.assertIn("B > works", text)

    def test_a_job_run_that_ends_early_is_new(self):  # H2
        self.answers = [("job:", 1, PANIC), ("base:", 1, GO_RED)]
        self.assertFalse(self.check("go test {files}", {"a/a_test.go": "package a // new\n"}, {"a/a_test.go": "package a\n"})[0])

    def test_a_runner_in_a_shell_string_gets_its_packages(self):  # M8
        self.assertTrue(self.check("sh -c 'go test {files}'", {"a/a_test.go": "package a\n"})[0])
        self.assertEqual(self.commands, ["job: sh -c 'go test ./a'"])
        filled = lang_tests.fill("sh -c 'make && cargo test {files}'", ["tests/it.rs"], self.d)[0]
        self.assertEqual(filled, ["sh -c 'make && cargo test --test it'"])
        self.assertEqual(lang_tests.fill("sh -c 'cd x && go test {files}'", ["a/a_test.go"], self.d), ([], ["a/a_test.go"]))

    def test_python_behind_an_npm_script_gets_its_files(self):  # L2
        self.write({"package.json": json.dumps({"scripts": {"pt": "pytest", "test": "node --test"}})})
        self.answers = [("job:", 1, "FAILED tests/test_a.py::test_new\n")]
        self.assertFalse(self.check("npm run pt -- {files}", {"tests/test_a.py": "x\n"})[0])
        self.assertEqual(lang_tests.fill("npm test -- {files}", ["tests/test_a.py"], self.d), ([], ["tests/test_a.py"]))

    def test_the_tests_that_use_the_changed_code_run(self):  # B4
        for cmd, base, changed, wanted in (
            (
                "node --test {files}",
                {"web/m.mjs": "1\n", "web/n.mjs": "import './m.mjs'\n", "web/n.test.mjs": "import x from './n'\n"},
                "web/m.mjs",
                "web/n.test.mjs",
            ),
            ("go test {files}", {"a/a.go": "package a\n", "b/b_test.go": 'package b\n\nimport "example.com/m/a"\n'}, "a/a.go", "./b"),
            ("cargo test {files}", {"src/lib.rs": "\n", "tests/it.rs": "#[test]\nfn x() {}\n"}, "src/lib.rs", "--test it"),
            ("run_cpp {files}", {"src/s.cpp": "\n", "src/s.h": "\n", "tests/s_test.cpp": '#include "../src/s.h"\n'}, "src/s.cpp", "tests/s_test.cpp"),
        ):
            with self.subTest(cmd):
                self.commands.clear()
                passed, text = self.check(cmd, {changed: "// new\n"}, base)
                self.assertTrue(passed, text)
                self.assertIn(wanted, " ".join(self.commands))
                git(self.d, "rm", "-rq", "--", *base)

    def test_changed_code_without_a_test_is_named(self):  # B4
        self.assertRegex(self.check("go test {files}", {"a/a.go": "package a\n"})[1], "NOT CHECKED: 1 changed code file.* a/a.go")


class SettingTest(gates.Repo):
    def test_a_rust_gate_listed_by_name_is_known(self):  # M6
        red = gates.CARGO_RED.format(test="tests::old", target="it")
        self.assertTrue(branches._known_red_ids([("cargo test", 1, 2, red)], ["unit"], {"cargo test": "unit"}))
        self.assertIsNone(branches._known_red_ids([("pytest", 1, 2, "FAILED tests/a.py::t\n")], ["unit"], {"pytest": "unit"}))

    def notice(self, settings):
        self.write({"pipeline.json": json.dumps({"preflight_red_base": False, **settings}), "scripts/dev.sh": "#!/bin/sh\n"})
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.suppress(Exception):
            branches.red_base_block(SimpleNamespace(dir=self.d, stage="s"))
        return err.getvalue()

    def test_a_removed_default_is_announced_until_the_project_sets_it(self):  # M7
        said = self.notice({})
        for key in ("docs_links_cmd", "dev_gate_full_cmds", "preflight_solo_rerun"):
            self.assertIn(f"`{key}` is not set", said)
        self.assertNotIn("affected_source_root", said)
        self.assertEqual(self.notice({"docs_links_cmd": "", "dev_gate_full_cmds": [], "preflight_solo_rerun": ""}), "")

    def test_a_filter_without_a_test_file_is_no_pass(self):  # L1
        none = "?   \texample.com/m/b\t[no test files]\n"
        red = testrun._run_line(self.d, "go test ./b -run TestNew", lambda *_a, **_k: SimpleNamespace(returncode=0, stdout=none, stderr=""), gates.SLOTS)
        self.assertEqual(red and red[0], FAIL)
        self.assertEqual(qrun._report_ok([none.strip("\n")], None, "/log", ["go", "test", "./b", "-run", "TestNew"])[1], 3)
        zero = SimpleNamespace(returncode=0, stdout="ℹ tests 0\nℹ pass 0\n", stderr="")
        red = testrun._run_line(self.d, "node --test 'test/*.test.js'", lambda *_a, **_k: zero, gates.SLOTS)
        self.assertEqual(red and red[0], FAIL)

    def test_a_cargo_filter_on_a_crate_without_tests_is_no_pass(self):  # L1
        none = "running 0 tests\n\ntest result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s\n"
        filtered = ("cargo test --lib store", "cargo test --test it -- store", "sh -c 'cargo test store 2>&1'")
        plain = ("cargo test", "cargo test -p store --test it -- --nocapture --test-threads 1", "sh -c 'cargo test 2>&1'")
        for cmd in (*filtered, *plain):
            with self.subTest(cmd):
                self.assertEqual(bool(lang_failures.picked_nothing(shlex.split(cmd), none)), cmd in filtered)

    def test_an_autofix_chain_inside_quotes_keeps_its_quotes(self):  # L3
        cmd = "sh -c 'echo {files:go} && echo {files:ts}'"
        self.assertEqual(dev_fix._filled(cmd, ["a.ts"]), "sh -c 'echo a.ts'")
        self.assertEqual(dev_fix._filled(cmd, ["a.py"]), "")
        self.assertEqual(dev_fix._filled(cmd + " && fmt {files}", ["a.py"]), "fmt a.py")

    def test_the_agent_files_offer_inline_code_beyond_python(self):  # B10
        agents = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "agents")
        for name in ("dev.md", "architect.md"):
            with open(os.path.join(agents, name), encoding="utf-8") as fh:
                self.assertIn("node -e", fh.read(), name)


if __name__ == "__main__":
    unittest.main()
