import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline.configuration import ENV_GUARD_ALLOW, ENV_GUARD_JOB, ENV_GUARD_MAIN, ENV_GUARD_WORKTREE, ENV_OUTPUT_FILES
from tests.support.tmpdirs import tracked_mkdtemp

GUARD = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "write_guard.py")


class WriteGuardOutputsTest(unittest.TestCase):
    """The exact Outputs files of a report task may be written from the dev session; their siblings, parents and symlinks to elsewhere may not."""

    def setUp(self):
        self.t = os.path.realpath(tracked_mkdtemp(prefix="wguard-out-"))
        self.main = f"{self.t}/claude-safe"
        self.wt = f"{self.main}/.wt/dev-cwd/task-2/claude-safe"
        self.work = f"{self.main}/.work/dev-cwd"
        for d in (self.wt, self.work, f"{self.t}/elsewhere"):
            os.makedirs(d)
        self.out = f"{self.work}/notes.md"
        self.env = {
            ENV_GUARD_WORKTREE: self.wt,
            ENV_GUARD_MAIN: self.main,
            ENV_GUARD_ALLOW: f"{self.main}/.work/reports",
            ENV_GUARD_JOB: "dev-cwd/task-2",
            ENV_OUTPUT_FILES: self.out,
        }

    def denied(self, path):
        payload = {"tool_name": "Write", "tool_input": {"file_path": path}, "cwd": self.wt}
        env = {k: v for k, v in os.environ.items() if not k.startswith("PIPELINE_GUARD_")}
        env.update(self.env)
        done = subprocess.run(
            [sys.executable, "-I", GUARD], check=False, input=json.dumps(payload), capture_output=True, text=True, timeout=30, env=env, cwd=os.sep
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return "permissionDecision" in done.stdout

    def test_exact_output_file_is_allowed(self):
        self.assertFalse(self.denied(self.out))

    def test_output_file_without_the_env_var_is_denied(self):
        self.env.pop(ENV_OUTPUT_FILES)
        self.assertTrue(self.denied(self.out))

    def test_sibling_file_is_denied(self):
        self.assertTrue(self.denied(f"{self.work}/other.md"))

    def test_parent_folder_path_is_denied(self):
        self.assertTrue(self.denied(self.work))

    def test_symlink_to_a_sibling_is_denied(self):
        target = f"{self.work}/other.md"
        open(target, "w", encoding="utf-8").close()
        os.symlink(target, self.out)
        self.assertTrue(self.denied(self.out))


if __name__ == "__main__":
    unittest.main()
