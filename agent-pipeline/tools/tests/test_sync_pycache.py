"""scripts/sync-claude-config.sh --apply deletes the __pycache__ dirs under ~/.claude/tools (stale bytecode must not outlive its source);
a dry run deletes nothing, and files outside a pycache dir are kept.

install-claude-config.sh and host_agents.py are stubbed; HOME is a temp dir that the test removes.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from pipeline.configuration.pipeline_src import pipeline_src_dir

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "sync-claude-config.sh"
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
}
FAKE_INSTALL = "exit 0\n"
FAKE_HOST_AGENTS = "import sys\n"


class SyncPycacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        self.home = self.tmp / "home"
        (self.repo / "scripts").mkdir(parents=True)
        (self.repo / "scripts" / "sync-claude-config.sh").write_text(SCRIPT.read_text())
        (self.repo / "scripts" / "install-claude-config.sh").write_text(FAKE_INSTALL)
        (self.repo / "scripts" / "host_agents.py").write_text(FAKE_HOST_AGENTS)
        self._git("init", "-q", "-b", "master")
        self.env = {**os.environ, **GIT_ENV, "HOME": str(self.home)}
        self.claude = self.home / ".claude"
        self.claude.mkdir(parents=True)
        self._ref_has(["agents/keep.md"], "v1")

    def _git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repo), "-c", "commit.gpgsign=false", *args],
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, **GIT_ENV},
        )

    def _ref_has(self, files, message):
        # replace the checkout's .claude/ with exactly these files and commit it
        claude_src = pipeline_src_dir(self.repo)
        shutil.rmtree(claude_src, ignore_errors=True)
        for name in files:
            path = claude_src / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"{name}\n")
        self._git("add", "-A")
        self._git("commit", "-q", "--allow-empty", "-m", message)

    def _run(self, *args):
        return subprocess.run(
            ["bash", str(self.repo / "scripts" / "sync-claude-config.sh"), *args],
            check=False,
            capture_output=True,
            text=True,
            env=self.env,
            timeout=60,
        )

    def _plant_pycache(self):
        # stale bytecode in two pycache dirs under the tools tree, a source file beside it, and a pycache outside tools
        nested = self.claude / "tools" / "pipeline" / "__pycache__"
        nested.mkdir(parents=True)
        (nested / "mod.cpython-312.pyc").write_bytes(b"stale")
        top = self.claude / "tools" / "__pycache__"
        top.mkdir(parents=True)
        (top / "tool.cpython-312.pyc").write_bytes(b"stale")
        (self.claude / "tools" / "tool.py").write_text("source\n")
        outside = self.claude / "agents" / "__pycache__"
        outside.mkdir(parents=True)
        (outside / "keep.cpython-312.pyc").write_bytes(b"other")

    def _pycache_dirs_under_tools(self):
        return sorted(str(p.relative_to(self.claude)) for p in (self.claude / "tools").rglob("__pycache__") if p.is_dir())

    def test_apply_removes_pycache_under_tools(self):
        self._plant_pycache()
        res = self._run("--apply")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self._pycache_dirs_under_tools(), [])
        self.assertTrue((self.claude / "tools" / "tool.py").exists())
        self.assertTrue((self.claude / "agents" / "__pycache__" / "keep.cpython-312.pyc").exists())

    def test_dry_run_keeps_pycache(self):
        self._plant_pycache()
        before = self._pycache_dirs_under_tools()
        res = self._run()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self._pycache_dirs_under_tools(), before)
        self.assertTrue(before)
        self.assertTrue((self.claude / "tools" / "__pycache__" / "tool.cpython-312.pyc").exists())


if __name__ == "__main__":
    unittest.main()
