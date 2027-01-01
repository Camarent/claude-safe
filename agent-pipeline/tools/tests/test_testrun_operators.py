"""testrun refuses a Test line with a bare shell operator, and a repo-local import error is a red test."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun


class _Case(unittest.TestCase):
    def _box(self, text, files=()):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(os.path.join(d, ".work", "s"))
        with open(os.path.join(d, ".work", "s", "t1.md"), "w", encoding="utf-8") as f:
            f.write("# t\n" + text)
        with open(os.path.join(d, "pipeline.local.json"), "w", encoding="utf-8") as f:
            f.write('{"worktrees": false}')
        for name in files:
            path = os.path.join(d, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8"):
                pass
        return d

    def _case(self, text, files=(), rc=0, err=""):
        d = self._box(text, files)
        calls = []

        def runner(argv, **_kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, rc, "", err)

        verdict, note = testrun.run("s", "t1", d, runner=runner, scan=lambda *_a: [])
        return verdict, note, calls


class BareOperatorTests(_Case):
    def test_bare_operator_test_line_is_refused_and_never_runs(self):
        for line in ("a one || b two", "a one ; b two", "a one | b two"):
            with self.subTest(line=line):
                verdict, note, calls = self._case(f"Test: {line}\n")
                self.assertEqual((verdict, calls), ("FAIL", []))
                self.assertIn(f"`{line}`", note)
                self.assertIn("cs-qrun -- bash -c", note)

    def test_bare_operator_lead_verified_line_is_refused_and_never_runs(self):
        verdict, note, calls = self._case("Test: a one | b two # lead-verified\n")
        self.assertEqual((verdict, calls), ("DONE", []))
        self.assertIn("FAIL lead-verified `a one | b two`", note)

    def test_quoted_operator_in_bash_c_and_and_chain_still_run(self):
        verdict, _note, calls = self._case("Test: cs-qrun -- bash -c 'a || b' && c three\n")
        self.assertEqual((verdict, calls), ("DONE", [["cs-qrun", "--", "bash", "-c", "a || b"], ["c", "three"]]))


class RepoLocalImportTests(_Case):
    def _missing(self, module, files):
        return self._case("Test: x\n", files=files, rc=1, err=f"ModuleNotFoundError: No module named '{module}'")

    def test_missing_submodule_of_a_repo_package_is_red(self):
        verdict, note, _calls = self._missing("mylib.sub", ["mylib/__init__.py"])
        self.assertEqual(verdict, "FAIL")
        self.assertIn("mylib.sub", note)

    def test_missing_name_of_a_repo_module_file_is_red(self):
        verdict, _note, _calls = self._missing("mylib", ["mylib.py"])
        self.assertEqual(verdict, "FAIL")

    def test_absent_third_party_module_stays_blocked(self):
        verdict, note, _calls = self._missing("nosuchpkg", ["other/__init__.py"])
        self.assertEqual(verdict, "BLOCKED")
        self.assertIn("not installed", note)


if __name__ == "__main__":
    unittest.main()
