"""The unit gate (scripts/dev.sh pytest) deselects a DB-fixture test outside the integration folder and keeps a plain test.

The marking lives in tests/conftest.py pytest_collection_modifyitems: a test under tests/integration gets the
`integration` marker by path, a test using the `db` fixture gets the `db` marker; dev.sh pytest runs
`-m "not db and not integration"`. The decoy files sit in a scratch subfolder of tests/ so the conftest hook applies.
"""

import os
import shutil
import subprocess
import sys
import unittest
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DEV_SH = os.path.join(ROOT, "scripts", "dev.sh")
TESTS_DIR = os.path.join(ROOT, "agent-pipeline", "tools", "tests")

DB_DECOY = 'def test_db(db):\n    assert db.execute("select 1").fetchone() == (1,)\n'
PLAIN_DECOY = "def test_plain():\n    assert True\n"


class GateDbMarkerTest(unittest.TestCase):
    def setUp(self):
        self.token = uuid.uuid4().hex
        self.folder = os.path.join(TESTS_DIR, f"gate_db_marker_{self.token}")
        os.makedirs(self.folder)
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.db_file = os.path.join(self.folder, "test_db_decoy.py")
        self.plain_file = os.path.join(self.folder, "test_plain_decoy.py")
        for path, body in ((self.db_file, DB_DECOY), (self.plain_file, PLAIN_DECOY)):
            with open(path, "w", encoding="utf-8") as f:
                f.write(body)

    def _run(self, argv):
        return subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=300, check=False)

    def test_unit_gate_deselects_db_test_and_keeps_plain_test(self):
        collected = self._run([DEV_SH, "pytest", "--collect-only", "-q", self.db_file, self.plain_file])
        out = collected.stdout + collected.stderr
        self.assertEqual(collected.returncode, 0, out)
        self.assertIn("test_plain_decoy.py: 1", out)  # --collect-only -q lists "<file>: <selected count>"
        self.assertNotIn("test_db_decoy.py", out)
        r = self._run([DEV_SH, "pytest", self.db_file, self.plain_file])
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        self.assertIn("1 passed, 1 deselected", out)

    def test_scratch_folder_decoy_is_git_ignored_and_plain_test_is_not(self):
        # a killed run leaves the scratch folder behind: its decoy files must not show as untracked
        ignored = self._run(["git", "check-ignore", "-q", self.db_file])
        self.assertEqual(ignored.returncode, 0, ignored.stderr)
        plain = self._run(["git", "check-ignore", "-q", os.path.join(TESTS_DIR, "test_gate_db_marker.py")])
        self.assertEqual(plain.returncode, 1, plain.stderr)  # 1 = not ignored

    def test_db_test_runs_when_no_marker_deselects_it(self):
        r = self._run([sys.executable, "-m", "pytest", "-q", self.db_file, self.plain_file])
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        self.assertIn("2 passed", out)


if __name__ == "__main__":
    unittest.main()
