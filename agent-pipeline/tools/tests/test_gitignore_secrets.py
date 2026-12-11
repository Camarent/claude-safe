"""Stray secret files under agent-pipeline are ignored by git; the pipeline settings file is not."""

import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
# Secret files that must never be tracked under the pipeline source dir.
IGNORED = ("agent-pipeline/.credentials.json", "agent-pipeline/settings.local.json", "agent-pipeline/.env", "agent-pipeline/.env.local")
# Tracked pipeline settings that must stay visible to git.
NOT_IGNORED = ("agent-pipeline/settings.json",)


def is_ignored(path):
    """Return True when git ignores the path (check-ignore exit 0), False when it does not (exit 1)."""
    done = subprocess.run(
        ["git", "-C", str(REPO), "check-ignore", "-q", "--no-index", path],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode not in (0, 1):
        raise RuntimeError(f"git check-ignore failed for {path}: {done.stderr.strip()}")
    return done.returncode == 0


class GitignoreSecretsTest(unittest.TestCase):
    def test_secret_files_are_ignored(self):
        for path in IGNORED:
            with self.subTest(path=path):
                self.assertTrue(is_ignored(path), f"{path} is not ignored by git")

    def test_pipeline_settings_are_not_ignored(self):
        for path in NOT_IGNORED:
            with self.subTest(path=path):
                self.assertFalse(is_ignored(path), f"{path} is ignored by git")


if __name__ == "__main__":
    unittest.main()
