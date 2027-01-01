"""pipeline.affected: a test that names a planned file (text scan, no import) is affected; a decoy naming another file is not."""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import affected
from pipeline.configuration import planning
from pipeline.configuration.paths import tool_cmd


class NameScanTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "tools")
        self.tests = os.path.join(self.root, "tests")
        self.put("pipeline/plan_check.py", "X = 1\n")
        self.put("pipeline/plan_files.py", "Y = 2\n")
        self.put("tests/test_pins_name.py", "import ast\nPINNED = 'plan_check.py'\n")
        self.put("tests/test_decoy.py", "DECOY = 'plan_files.py'\n")

    def put(self, rel, text):
        full = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(text)

    def planned(self, rel):
        return os.path.join(self.root, rel)

    def test_test_naming_planned_file_is_listed(self):
        got = affected.importers([self.planned("pipeline/plan_check.py")], self.tests, self.root)
        self.assertEqual(got, ["test_pins_name.py"])

    def test_decoy_naming_other_file_is_not_listed(self):
        got = affected.importers([self.planned("pipeline/plan_check.py")], self.tests, self.root)
        self.assertNotIn("test_decoy.py", got)

    def test_helper_and_conftest_naming_planned_file_are_not_listed(self):
        self.put("tests/helper_pins.py", "PINNED = 'plan_check.py'\n")
        self.put("tests/conftest.py", "import pipeline.plan_check\n")
        got = affected.importers([self.planned("pipeline/plan_check.py")], self.tests, self.root)
        self.assertEqual(got, ["test_pins_name.py"])

    def test_script_name_pattern_matches_planning_config(self):
        self.assertEqual(affected.AFFECTED_TEST_NAME_RE.pattern, planning.AFFECTED_TEST_NAME_RE)

    def test_real_script_isolated_run_on_one_path_exits_zero(self):
        # The env is a copy of os.environ, so the HOME guard (test_subprocess_env_home) accepts it.
        real_script = shlex.split(tool_cmd("pipeline/affected.py"))[-1]
        planned_path = os.path.join(os.path.dirname(real_script), "configuration", "planning.py")
        source_root = os.path.dirname(os.path.dirname(real_script))
        done = subprocess.run(
            [*shlex.split(tool_cmd("pipeline/affected.py")), "--root", source_root, planned_path],
            capture_output=True,
            text=True,
            env=dict(os.environ),
            check=True,
        )
        self.assertEqual(done.returncode, 0)

    def run_copied_script(self):
        # The CLI resolves its tree from its own location and imports the pipeline package, so run a copy of the package placed in the fixture tree.
        real_script = shlex.split(tool_cmd("pipeline/affected.py"))[-1]
        shutil.copytree(os.path.dirname(real_script), os.path.join(self.root, "pipeline"), ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
        copied = os.path.join(self.root, "pipeline", "affected.py")
        prefix = shlex.split(tool_cmd("pipeline/affected.py"))[:-1]
        done = subprocess.run(
            [*prefix, copied, "--root", self.root, self.planned("pipeline/plan_check.py")],
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    def test_script_run_lists_name_pinning_test(self):
        self.assertEqual(self.run_copied_script(), "test_pins_name.py")

    def test_script_run_lists_sub_folder_files_without_a_ptest_project(self):
        self.put("tests/sub/test_deep.py", "from pipeline import plan_check\n")
        self.assertEqual(self.run_copied_script(), "sub/test_deep.py,test_pins_name.py")

    def test_script_run_skips_sub_folder_files_for_a_ptest_project(self):
        self.put("tests/sub/test_deep.py", "from pipeline import plan_check\n")
        self.put("pipeline.json", json.dumps({"test_files": {"test_*.py": "scripts/dev.sh test {files}"}}))
        self.assertEqual(self.run_copied_script(), "test_pins_name.py")


if __name__ == "__main__":
    unittest.main()
