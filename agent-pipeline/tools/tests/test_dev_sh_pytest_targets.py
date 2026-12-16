"""scripts/dev.sh pytest: a basename glob skips the worktree and work folders under the repo root."""

import contextlib
import os
import shutil
import subprocess
import unittest
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DEV_SH = os.path.join(ROOT, "scripts", "dev.sh")
THIS_FILE = "test_dev_sh_pytest_targets.py"
DECOY_BODY = "def test_decoy():\n    pass\n"


class PytestTargetsTest(unittest.TestCase):
    def setUp(self):
        self.token = uuid.uuid4().hex
        self.glob = "test_dev_sh_pytest_targets*.py"
        self.decoy_name = f"test_dev_sh_pytest_targets_{self.token}_decoy.py"
        for folder in (".wt", ".work"):
            decoy_dir = os.path.join(ROOT, folder, self.token)
            os.makedirs(decoy_dir)
            self.addCleanup(shutil.rmtree, decoy_dir, True)
            self.addCleanup(_rmdir_if_empty, os.path.join(ROOT, folder))
            with open(os.path.join(decoy_dir, self.decoy_name), "w", encoding="utf-8") as f:
                f.write(DECOY_BODY)

    def test_glob_skips_worktree_and_work_folders(self):
        r = subprocess.run(
            [DEV_SH, "pytest", "--collect-only", "-q", self.glob],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn(self.decoy_name, r.stdout)
        self.assertIn(THIS_FILE, r.stdout)


def _rmdir_if_empty(path):
    with contextlib.suppress(OSError):
        os.rmdir(path)


if __name__ == "__main__":
    unittest.main()
