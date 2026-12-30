"""What the output of a test run says, for runners other than pytest: the failed tests, the gate comparison with the base, a run that ended early or held
no test."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import gate_failures
from pipeline import lang_failures

GO = "--- FAIL: TestOld (0.00s)\n    store_test.go:9: got 1\nFAIL\nFAIL\texample.com/m/store\t0.002s\nok  \texample.com/m/api\t0.001s\nFAIL\n"
GO_TWO = GO.replace("--- FAIL: TestOld", "--- FAIL: TestNew (0.00s)\n    store_test.go:20: got 2\n--- FAIL: TestOld")
GO_BUILD = "# example.com/m/store [example.com/m/store.test]\nstore/store_test.go:5:2: undefined: Cut\nFAIL\texample.com/m/store [build failed]\nFAIL\n"
CARGO = (
    "   Compiling demo v0.1.0 (/w/demo)\nrunning 2 tests\ntest old ... FAILED\ntest fine ... ok\n\nfailures:\n\n---- old stdout ----\n"
    "thread 'old' panicked at tests/it.rs:4:5:\nboom\n\nfailures:\n    old\n\n"
    "test result: FAILED. 1 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s\n\nerror: test failed, to rerun pass `--test it`\n"
)
CARGO_MORE_GREEN = CARGO.replace("test fine ... ok", "test fine ... ok\ntest extra ... ok").replace("1 passed;", "2 passed;").replace("running 2", "running 3")
CARGO_TWO = CARGO.replace("failures:\n    old\n", "failures:\n    new\n    old\n")
CARGO_WHOLE = CARGO + "error: 1 target failed:\n    `--test it`\n"
NODE = (
    "✔ fine (0.3ms)\n✖ old (0.9ms)\nℹ tests 2\nℹ pass 1\nℹ fail 1\n\n✖ failing tests:\n\ntest at src/a.test.mjs:4:1\n✖ old (0.9ms)\n"
    "  AssertionError [ERR_ASSERTION]: 1 == 2\n"
)
NODE_TWO = NODE + "\ntest at src/a.test.mjs:9:1\n✖ new (0.4ms)\n  AssertionError [ERR_ASSERTION]: 3 == 4\n"
JEST = "FAIL src/a.test.ts\n  ● store \u203a old\n\n    expect(received).toBe(expected)\n\nTests:       1 failed, 1 passed, 2 total\n"
JEST_TWO = JEST.replace("\nTests:       1 failed", "\n  ● store \u203a new\n\n    boom\n\nTests:       2 failed")
GTEST = "[ RUN      ] Store.Old\n[  FAILED  ] Store.Old (0 ms)\n[  PASSED  ] 1 test.\n[  FAILED  ] 1 test, listed below:\n[  FAILED  ] Store.Old\n"
CTEST = "50% tests passed, 1 tests failed out of 2\n\nThe following tests FAILED:\n\t  1 - store_test (Failed)\nErrors while running CTest\n"


def ids(text):
    return [f.id for f in lang_failures.failures(text)]


def same_failures(job, base):
    """-> True when the job run shows nothing that the base run does not."""
    return not gate_failures.new_finding(job, base)


class SameFailuresTest(unittest.TestCase):
    def test_a_second_failure_in_a_red_package_or_file_is_the_jobs_own(self):
        samples = {"go": (GO, GO_TWO), "cargo": (CARGO, CARGO_TWO), "node": (NODE, NODE_TWO), "jest": (JEST, JEST_TWO)}
        samples["gtest"] = (GTEST, GTEST + "[  FAILED  ] Store.New\n")
        samples["ctest"] = (CTEST, CTEST.replace("(Failed)\n", "(Failed)\n\t  2 - api_test (Failed)\n"))
        for runner, (base, job) in samples.items():
            with self.subTest(runner):
                self.assertFalse(same_failures(job, base))
                self.assertTrue(same_failures(base, base))

    def test_a_new_green_test_beside_the_old_red_one_is_cleared(self):
        self.assertTrue(same_failures(CARGO_MORE_GREEN, CARGO))
        self.assertTrue(same_failures(NODE.replace("✔ fine (0.3ms)", "✔ fine (0.3ms)\n✔ extra (0.1ms)").replace("pass 1", "pass 2"), NODE))
        self.assertTrue(same_failures(JEST.replace("1 passed, 2 total", "2 passed, 3 total"), JEST))

    def test_the_same_test_name_in_another_package_is_the_jobs_own(self):
        self.assertFalse(same_failures(GO + GO.replace("m/store", "m/other"), GO))

    def test_a_package_that_does_not_build_is_cleared_only_for_the_same_errors(self):
        self.assertTrue(same_failures(GO_BUILD, GO_BUILD))
        self.assertFalse(same_failures(GO_BUILD.replace("undefined: Cut", "undefined: Cut\nstore/store_test.go:9:2: undefined: Paste"), GO_BUILD))

    def test_an_output_no_row_reads_is_compared_line_by_line(self):
        base = "warning: old lint\n --> src/a.rs:3:1\nerror: old lint is denied\n"
        self.assertTrue(same_failures("    Checking demo v0.1.0\n" + base, base))
        self.assertFalse(same_failures(base + "error: new lint is denied\n", base))

    def test_what_a_cleared_run_did_not_reach_is_named(self):
        self.assertIn("cargo stopped", gate_failures.unseen(CARGO))
        self.assertIn("panic", gate_failures.unseen("panic: boom\n" + GO))
        self.assertIn("m/store", gate_failures.unseen(GO_BUILD))
        for text in (CARGO_WHOLE, GO, NODE, JEST):
            self.assertEqual(gate_failures.unseen(text), "")


class ReadTest(unittest.TestCase):
    def test_the_place_of_a_failure_runs_it_again(self):
        places = {GO: ("example.com/m/store",), CARGO: ("--test", "it"), NODE: ("src/a.test.mjs",), JEST: ("src/a.test.ts",), CTEST: (), GTEST: ()}
        for text, target in places.items():
            with self.subTest(target=target):
                self.assertEqual({f.target for f in lang_failures.failures(text)}, {target})

    def test_a_vitest_and_a_playwright_failure_name_file_and_test(self):
        self.assertEqual(ids(" FAIL  src/a.test.ts > store > old\nAssertionError: x\n"), ["src/a.test.ts store > old"])
        text = "  1) [chromium] \u203a e2e/a.spec.ts:3:5 \u203a opens the store ──────\n"
        self.assertEqual([f.at for f in lang_failures.failures(text)], ["e2e/a.spec.ts"])

    def test_a_name_filter_without_a_match_is_told_from_a_package_without_tests(self):
        none = "ok  \texample.com/m/store\t0.001s [no tests to run]\n"
        self.assertIn("no test ran", lang_failures.picked_nothing(["go", "test", "./store", "-run", "Nope"], none))
        self.assertIn("no test ran", lang_failures.picked_nothing(["sh", "-c", "go test ./store -run Nope"], none))
        self.assertEqual(lang_failures.picked_nothing(["go", "test", "./store"], none), "")
        self.assertEqual(lang_failures.picked_nothing(["go", "test", "./...", "-run", "TestOld"], none + "ok  \texample.com/m/api\t0.001s\n"), "")

    def test_a_missing_package_is_named_with_its_language(self):
        samples = {
            "Error [ERR_MODULE_NOT_FOUND]: Cannot find package 'left-pad' imported from /w/a.mjs": ("javascript", "left-pad"),
            "a.go:4:2: no required module provides package github.com/x/y; to add it:": ("go", "github.com/x/y"),
            "ModuleNotFoundError: No module named 'yaml'": ("python", "yaml"),
        }
        for text, (language, package) in samples.items():
            found = lang_failures.missing_package(text)
            assert found is not None
            self.assertEqual((found[0].name, found[1]), (language, package))
        self.assertIsNone(lang_failures.missing_package("Error: Cannot find module './store'"))


if __name__ == "__main__":
    unittest.main()
