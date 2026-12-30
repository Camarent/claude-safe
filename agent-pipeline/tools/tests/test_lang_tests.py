"""Test files and test commands of any language: which file is a test, and how one test file is run."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import lang_tests, lang_units
from tests.support.tmpdirs import tracked_mkdtemp

TREE = {
    "go.mod": "module example.com/m\n\ngo 1.27\n",
    "store/store_test.go": "package store\n",
    "api/api_test.go": "package api\n",
    "Cargo.toml": '[package]\nname = "demo"\n',
    "src/lib.rs": "#[cfg(test)]\nmod tests {\n    #[test]\n    fn cut() {}\n}\n",
    "src/plain.rs": "pub fn cut() {}\n",
    "tests/it.rs": "#[test]\nfn it() {}\n",
    "crates/x/Cargo.toml": '[package]\nname = "x"\n',
    "crates/x/tests/deep.rs": "#[test]\nfn deep() {}\n",
    "web/a.test.ts": "",
}


class LangTestsTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        for path, text in TREE.items():
            full = os.path.join(self.d, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(text)

    def fill(self, template, *files):
        return lang_tests.fill(template, list(files), self.d)

    def test_a_test_file_is_known_in_each_language(self):
        for path in ("tests/it.rs", "a/b_test.go", "src/a.test.tsx", "src/__tests__/a.js", "tests/store.cpp", "store_unittest.cc", "tests/test_a.py"):
            self.assertTrue(lang_tests.is_test_file(path), path)
        for path in ("src/lib.rs", "a/b.go", "src/a.ts", "src/latest.cpp", "tests/common/mod.rs", "tests/conftest.py"):
            self.assertFalse(lang_tests.is_test_file(path), path)
        self.assertTrue(lang_tests.holds_inline_test(self.d, "src/lib.rs"))
        self.assertFalse(lang_tests.holds_inline_test(self.d, "src/plain.rs"))

    def test_a_file_in_a_test_folder_that_no_rule_reads_is_only_maybe_a_test(self):
        self.assertTrue(lang_tests.maybe_test("tests/store.zz") or lang_tests.maybe_test("test/StoreSpec.scala"))
        self.assertTrue(lang_tests.maybe_test("test/helper.js"))
        self.assertFalse(lang_tests.maybe_test("tests/helper.py"))

    def test_go_gets_packages_and_cargo_gets_targets(self):
        self.assertEqual(self.fill("go test {files}", "store/store_test.go", "api/api_test.go"), (["go test ./store ./api"], []))
        self.assertEqual(self.fill("cargo test {files}", "tests/it.rs", "src/lib.rs"), (["cargo test --test it --lib"], []))
        self.assertEqual(self.fill("cargo test --test {files}", "tests/it.rs"), (["cargo test --test it"], []))
        self.assertEqual(self.fill("cargo test {files}", "crates/x/tests/deep.rs"), (["cargo test --manifest-path crates/x/Cargo.toml --test deep"], []))

    def test_files_of_another_language_are_handed_back(self):
        self.assertEqual(self.fill("go test {files}", "store/store_test.go", "web/a.test.ts"), (["go test ./store"], ["web/a.test.ts"]))
        self.assertEqual(self.fill("npx vitest run {files}", "web/a.test.ts", "tests/it.rs"), (["npx vitest run web/a.test.ts"], ["tests/it.rs"]))

    def test_ctest_gets_a_pattern_of_names(self):
        self.assertEqual(self.fill("ctest --test-dir build -R {files}", "tests/store_test.cpp"), (["ctest --test-dir build -R '^(store_test)$'"], []))
        self.assertEqual(self.fill("ctest --test-dir build {files}", "tests/store_test.cpp"), ([], ["tests/store_test.cpp"]))

    def test_a_failed_target_runs_alone_with_the_options_of_the_gate(self):
        self.assertEqual(lang_tests.alone("go test -race ./...", ("example.com/m/store",)), "go test -race example.com/m/store")
        self.assertEqual(lang_tests.alone("cargo test --workspace --locked", ("--test", "it")), "cargo test --locked --test it")
        self.assertEqual(lang_tests.alone("go vet ./... && go test ./...", ("example.com/m/store",)), "")
        self.assertEqual(lang_tests.alone("make test", ("example.com/m/store",)), "")

    def test_the_place_of_a_failure_is_matched_to_the_file_and_the_checkout(self):
        self.assertTrue(lang_units.lies_in(self.d, "store/store_test.go", ("example.com/m/store",), lang_tests.GO_UNIT))
        self.assertFalse(lang_units.lies_in(self.d, "api/api_test.go", ("example.com/m/store",), lang_tests.GO_UNIT))
        self.assertTrue(lang_units.lies_in(self.d, "src/lib.rs", ("--lib",), lang_tests.CARGO_UNIT))
        self.assertFalse(lang_units.lies_in(self.d, "crates/x/tests/deep.rs", ("-p", "demo", "--test", "deep"), lang_tests.CARGO_UNIT))
        self.assertTrue(lang_units.target_exists(self.d, ("example.com/m/store",), lang_tests.GO_UNIT))
        self.assertFalse(lang_units.target_exists(self.d, ("example.com/m/gone",), lang_tests.GO_UNIT))
        self.assertTrue(lang_units.target_exists(self.d, ("-p", "x", "--test", "deep"), lang_tests.CARGO_UNIT))
        self.assertFalse(lang_units.target_exists(self.d, ("--test", "gone"), lang_tests.CARGO_UNIT))


if __name__ == "__main__":
    unittest.main()
