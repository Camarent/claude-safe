"""scripts/sync-claude-config.sh --compare against a real install: --apply then --compare exits 0; a real difference exits 10.

Unlike test_sync_script.py (fake install), this runs the real scripts/install-claude-config.sh and host_agents.py in a
temp repo copy with a temp HOME. The class builds one pipeline copy and runs the real --apply once into one HOME
(setUpClass); each test works on its own copy of both, so a test's commits and edits never reach another test.
Everything is removed by addClassCleanup / addCleanup.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from repo_layout import pipeline_src

REPO = Path(__file__).resolve().parents[3]
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}
# tests/ is about 60% of the tracked files, and the sync script loops over every tracked file in shell: no test here reads it.
COPY_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".work", "logs", "parked", "tests")


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True, env={**os.environ, **GIT_ENV}
    )


def _sync(repo, home, *args):
    env = {**os.environ, **GIT_ENV, "HOME": str(home)}
    return subprocess.run(["bash", str(repo / "scripts" / "sync-claude-config.sh"), *args], check=False, capture_output=True, text=True, env=env, timeout=300)


class SyncCompareTests(unittest.TestCase):
    template: Path

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.template = Path(tmp.name)
        repo = cls.template / "repo"
        home = cls.template / "home"
        (repo / "scripts").mkdir(parents=True)
        home.mkdir()
        for name in ("sync-claude-config.sh", "install-claude-config.sh", "host_agents.py"):
            shutil.copy(REPO / "scripts" / name, repo / "scripts" / name)
        shutil.copytree(pipeline_src(__file__), repo / pipeline_src(__file__).name, ignore=COPY_IGNORE)
        _git(repo, "init", "-q", "-b", "master")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "copy of the pipeline")
        res = _sync(repo, home, "--apply")
        if res.returncode != 0:
            raise AssertionError(res.stdout + res.stderr)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.home = Path(self.tmp.name) / "home"
        shutil.copytree(self.template / "repo", self.repo)
        shutil.copytree(self.template / "home", self.home)

    def _git(self, *args):
        return _git(self.repo, *args)

    def _run(self, *args):
        return _sync(self.repo, self.home, *args)

    def test_apply_then_compare_exits_0_and_lists_no_agent(self):
        res = self._run("--compare")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("matches commit", res.stdout)
        self.assertNotIn("agents/", res.stdout)

    def test_changed_tool_file_in_home_does_not_block(self):
        tool = self.home / ".claude" / "tools" / "pipeline" / "cmdindex.py"
        tool.write_text(tool.read_text() + "\n# edited on the host\n")
        res = self._run("--compare")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("tools/pipeline/cmdindex.py", res.stdout)
        self.assertIn("not blocking", res.stdout)

    def test_code_on_stage_branch_is_compared_to_master_not_blocking(self):
        self._git("checkout", "-q", "-b", "stage/feature")
        tool = self.repo / pipeline_src(__file__).name / "tools" / "pipeline" / "cmdindex.py"
        tool.write_text(tool.read_text() + "\n# stage change, not on master\n")
        self._git("commit", "-q", "-am", "stage change")
        res = self._run("--compare", "stage/feature")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("code matches master", res.stdout)

    def test_agent_on_stage_branch_still_blocks(self):
        self._git("checkout", "-q", "-b", "stage/feature")
        agent = self.repo / pipeline_src(__file__).name / "agents" / "dev.md"
        agent.write_text(agent.read_text() + "\nstage agent change\n")
        self._git("commit", "-q", "-am", "stage agent change")
        res = self._run("--compare", "stage/feature")
        self.assertEqual(res.returncode, 10, res.stdout + res.stderr)
        self.assertIn("agents practices", res.stdout)

    def test_practice_on_stage_branch_still_blocks(self):
        self._git("checkout", "-q", "-b", "stage/feature")
        practice = self.repo / pipeline_src(__file__).name / "practices" / "bash.md"
        practice.write_text(practice.read_text() + "\nstage practice change\n")
        self._git("commit", "-q", "-am", "stage practice change")
        res = self._run("--compare", "stage/feature")
        self.assertEqual(res.returncode, 10, res.stdout + res.stderr)
        self.assertIn("practices/bash.md", res.stdout)

    def test_changed_agent_body_in_home_exits_10(self):
        agent = self.home / ".claude" / "agents" / "dev.md"
        agent.write_text(agent.read_text() + "\nextra line\n")
        res = self._run("--compare")
        self.assertEqual(res.returncode, 10, res.stdout + res.stderr)
        self.assertIn("agents/dev.md", res.stdout)
