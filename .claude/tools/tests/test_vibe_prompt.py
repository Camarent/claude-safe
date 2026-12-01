"""vibe_prompt.render: role rules, lp lines first, guideline digest, stop rule; no Claude-only tool, no repo context file; a fake vibe runs the lp line."""

import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import vibe_prompt
from pipeline.configuration import VIBE_CLAUDE_ONLY_TOOLS

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
AGENTS_DIR = os.path.join(REPO_ROOT, ".claude", "agents")
CLAUDE_WORD = re.compile(r"\b(" + "|".join(VIBE_CLAUDE_ONLY_TOOLS) + r")\b")

FIXTURE_AGENT = """---
name: fixture
tools: Read, Edit, Bash, Task, TodoWrite
---

Code navigation: `lp nav outline FILE` before grep or whole-file reads.
Role rule: never edit docs.
Model set on every Agent call.
Keep this rule. Model set on every Agent call. Keep that rule.
Plain rule line.
"""

# one concrete role rule per real agent file that must reach the prompt (the Claude-only sentence of dev's Bash rules line is dropped)
REAL_RULES = {
    "dev": [
        "Bash rules: One Bash command per call.",
        "Never run a full gate command",
        "A Bash call that hits the agent tool timeout is never a reason to report BLOCKED",
    ],
    "docs-writer": [
        "Root rule: use exactly the given root",
        "Never overwrite an existing doc with Write",
    ],
}

# a dojo-kit style context file: its marker must never reach the prompt or the session args
DOJO_MARKER = "DOJO-KIT-CONTEXT-MARKER"


def _tmpdir(case):
    t = tempfile.TemporaryDirectory()
    case.addCleanup(t.cleanup)
    return t.name


def _real_agent(name):
    with open(os.path.join(AGENTS_DIR, name + ".md"), encoding="utf-8") as fh:
        return fh.read()


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.repo = _tmpdir(self)
        with open(os.path.join(self.repo, "AGENTS.md"), "w", encoding="utf-8") as fh:
            fh.write(f"# dojo kit\n{DOJO_MARKER}\n")
        self.gdir = _tmpdir(self)
        for name, text in (("base.md", "BASE LINE"), ("python.md", "PY LINE"), ("js.md", "JS LINE")):
            with open(os.path.join(self.gdir, name), "w", encoding="utf-8") as fh:
                fh.write(text + "\n")

    def render(self, agent=FIXTURE_AGENT, paths=("pipeline/a.py",)):
        return vibe_prompt.render(agent, "Fix the bug.", self.repo, list(paths), self.gdir)

    def test_role_rules_and_stop_rule_present(self):
        prompt, _ = self.render()
        self.assertIn("Role rule: never edit docs.", prompt)
        self.assertIn("Plain rule line.", prompt)
        self.assertIn("Keep this rule. Keep that rule.", prompt)
        self.assertIn("Stop rule:", prompt)
        self.assertIn("Fix the bug.", prompt)

    def test_lp_lines_come_before_any_grep(self):
        prompt, _ = self.render()
        self.assertIn("lp nav outline FILE", prompt)
        self.assertLess(prompt.index("lp nav outline"), prompt.index("grep"))

    def test_guideline_paths_for_changed_type_only(self):
        prompt, _ = self.render()
        self.assertIn(os.path.join(self.gdir, "base.md"), prompt)
        self.assertIn(os.path.join(self.gdir, "python.md"), prompt)
        self.assertNotIn(os.path.join(self.gdir, "js.md"), prompt)

    def test_real_dev_and_docs_writer_keep_rules_and_lp_lines(self):
        for name, rules in REAL_RULES.items():
            with self.subTest(agent=name):
                prompt, _ = vibe_prompt.render(_real_agent(name), "Fix the bug.", self.repo, ["pipeline/a.py"], self.gdir)
                for rule in rules:
                    self.assertIn(rule, prompt)
                self.assertIn("lp nav", prompt)
                self.assertIn("lp find", prompt)
                self.assertLess(prompt.index("lp nav"), prompt.index("grep"))
                self.assertIn("Stop rule:", prompt)
                self.assertIn(os.path.join(self.gdir, "python.md"), prompt)

    def test_no_claude_only_tool_named(self):
        prompt, _ = self.render()
        self.assertIsNone(CLAUDE_WORD.search(prompt))
        self.assertNotIn("Model set on every", prompt)
        for name in ("dev", "docs-writer"):
            with self.subTest(agent=name):
                prompt, _ = vibe_prompt.render(_real_agent(name), "Fix the bug.", self.repo, ["pipeline/a.py"], self.gdir)
                self.assertIsNone(CLAUDE_WORD.search(prompt))

    def test_repo_context_file_not_copied_or_referenced(self):
        prompt, args = self.render()
        self.assertNotIn(DOJO_MARKER, prompt)
        self.assertNotIn("AGENTS.md", prompt)
        self.assertEqual(args, ["-p", prompt])
        for arg in args:
            self.assertNotIn("AGENTS.md", arg)
            self.assertNotIn("context", arg)

    def test_fake_vibe_runs_lp_nav_outline_from_prompt(self):
        fakebin = _tmpdir(self)
        lp = os.path.join(fakebin, "lp")
        with open(lp, "w", encoding="utf-8") as fh:
            fh.write(f"#!{sys.executable}\nimport sys\nsys.exit(0 if sys.argv[1:3] == ['nav', 'outline'] else 2)\n")
        os.chmod(lp, os.stat(lp).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        vibe = os.path.join(fakebin, "fake_vibe.py")
        with open(vibe, "w", encoding="utf-8") as fh:
            fh.write(
                "import re, subprocess, sys\n"
                "prompt = sys.argv[sys.argv.index('-p') + 1]\n"
                "cmd = re.search(r'lp nav outline \\S+', prompt).group(0)\n"
                "sys.exit(subprocess.run(cmd.split()).returncode)\n"
            )
        _, args = self.render()
        env = {**os.environ, "PATH": fakebin + os.pathsep + os.environ.get("PATH", "")}
        done = subprocess.run([sys.executable, "-I", vibe, *args], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
