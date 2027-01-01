"""Every test file of this repo is run by a check: a test in a folder that no command collects stays red without anybody seeing it."""

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ptest
from tests.repo_layout import repo_root
from tests.support.ci_drift import check_steps

ROOT = repo_root(__file__)
TESTS = Path(__file__).resolve().parent
INTEGRATION = TESTS / "integration"  # run by `scripts/dev.sh itest`
DEV_SH = ROOT / "scripts" / "dev.sh"
CI_FILE = ROOT / ".github" / "workflows" / "ci.yml"
PY_TEST_NAME = re.compile(r"^test_.*\.py$")
PY_SUFFIX_NAME = re.compile(r"_test\.py$")  # a test only when it imports a test framework: pipeline/phases_test.py is a module of the product
PY_TEST_IMPORT = re.compile(r"^\s*(?:import|from) (?:unittest|pytest)\b", re.MULTILINE)
OTHER_TEST_NAME = re.compile(r"^test_.*\.[cm]?[jt]sx?$|\.(?:test|spec)\.[cm]?[jt]sx?$|_test\.go$")
SKIP_DIRS = {"node_modules", "__pycache__"}


def is_test_file(path):
    """-> True when PATH is a test file by its name, or for `<name>_test.py` by its test framework import."""
    if PY_SUFFIX_NAME.search(path.name) and not PY_TEST_NAME.match(path.name):
        return bool(PY_TEST_IMPORT.search(path.read_text(encoding="utf-8")))
    return bool(PY_TEST_NAME.match(path.name) or OTHER_TEST_NAME.search(path.name))


def find_test_files(root):
    """-> the test files below ROOT, sorted; folders whose name starts with a dot (git, venv, worktrees, work files) are not part of the repo's tree."""
    found = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS]
        found += [Path(folder, n) for n in names if is_test_file(Path(folder, n))]
    return sorted(found)


def not_run(root, tests, integration, dev_text):
    """-> the test files below ROOT (repo paths) that nothing runs: ptest takes those directly in TESTS, itest those below INTEGRATION, and a step of the dev script DEV_TEXT any file its command names."""
    by_ptest = {tests / name for name in ptest.select_files(tests, ["test_*.py"])}
    missed = []
    for path in find_test_files(root):
        rel = path.relative_to(root).as_posix()
        by_itest = integration in path.parents and PY_TEST_NAME.match(path.name)
        if path not in by_ptest and not by_itest and not re.search(rf"(?m)^\s*\w+\) .*{re.escape(rel)}(?:\s|$)", dev_text):
            missed.append(rel)
    return missed


class EveryTestFileRunsTest(unittest.TestCase):
    def test_no_test_file_is_outside_what_runs(self):
        missed = not_run(ROOT, TESTS, INTEGRATION, DEV_SH.read_text(encoding="utf-8"))
        self.assertEqual(missed, [], "no check runs these test files: move them to agent-pipeline/tools/tests")

    def test_the_commands_that_run_them_are_in_place(self):
        dev_sh = DEV_SH.read_text(encoding="utf-8")
        ci = CI_FILE.read_text(encoding="utf-8")
        self.assertRegex(dev_sh, rf"(?m)^\s*itest\).*{re.escape(INTEGRATION.relative_to(ROOT).as_posix())}")
        self.assertLessEqual({"itest", "uxshots"}, set(check_steps(dev_sh)))
        self.assertRegex(ci, r"(?m)run: scripts/dev\.sh check$")
        self.assertRegex(ci, r"(?m)run: scripts/dev\.sh cov --shard")


class NotRunTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.tests = self.root / "tools" / "tests"

    def missed(self, rel, text="", dev_text=""):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        self.tests.mkdir(parents=True, exist_ok=True)
        return not_run(self.root, self.tests, self.tests / "integration", dev_text)

    def test_a_file_no_command_takes_is_named(self):
        for rel in ("tools/pipeline/tests/test_a.py", "tools/tests/sub/test_b.py", "tools/test_c.js", "web/d.test.mjs", "svc/e_test.go"):
            with self.subTest(rel):
                self.assertIn(rel, self.missed(rel))

    def test_a_suffix_name_counts_only_with_a_test_framework_import(self):
        self.assertEqual(self.missed("tools/tests/f_test.py", "def test_phases():\n    pass\n"), [])
        self.assertEqual(self.missed("tools/tests/f_test.py", "import unittest\n"), ["tools/tests/f_test.py"])

    def test_a_collected_file_is_not_named(self):
        self.assertEqual(self.missed("tools/tests/test_a.py"), [])
        self.assertEqual(self.missed("tools/tests/integration/test_b.py"), [])

    def test_a_file_a_dev_script_step_names_is_not_named(self):
        self.assertEqual(self.missed("tools/test_c.js", dev_text="  ux) node --test tools/test_c.js ;;\n"), [])
        self.assertEqual(self.missed("tools/test_c.js", dev_text="# node --test tools/test_c.js\n"), ["tools/test_c.js"])


if __name__ == "__main__":
    unittest.main()
