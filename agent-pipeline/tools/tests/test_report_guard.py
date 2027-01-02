"""The write rule of the agents that may write only their own report, on the Claude route (review_guard) and the Vibe route (vibe_confine)."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import review_guard
from pipeline import provider_vibe, session, vibe_confine
from pipeline.configuration import ENV_AGENT_KIND, ENV_REPORT_FILE, ENV_SCRATCH_DIR, report_input_path
from pipeline.configuration.verdicts import MERGER, REPORT_ONLY_AGENTS
from pipeline.vibe_guard import VIBE_HOOKS_NAME, frontmatter_tools
from pipeline.vibe_outputs import OUTPUT_ARG

GUARD = os.path.abspath(review_guard.__file__)
AGENTS = Path(GUARD).parents[1] / "agents"
WRITE, EDIT = vibe_confine.WRITE_TOOLS


class StageFiles(unittest.TestCase):
    """A project with source, a stage with the session's report and another one, and links that lead out of the reports folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        reports = os.path.join(self.root, ".work", "s", "reports")
        os.makedirs(reports)
        self.source = os.path.join(self.root, "app.py")
        Path(self.source).write_text("x = 1\n", encoding="utf-8")
        self.report = os.path.join(reports, "report-a1.md")
        self.own = report_input_path(self.report)
        os.symlink(self.root, os.path.join(reports, "up"))
        os.symlink(self.source, os.path.join(reports, "link.md.in"))
        self.scratch = os.path.join(self.root, ".work", "s", "tmp")
        os.makedirs(self.scratch)
        os.symlink(self.root, os.path.join(self.scratch, "up"))
        os.symlink(self.source, os.path.join(self.scratch, "app.py"))
        self.denied = {
            "source": self.source,
            "relative source": "app.py",
            "the report itself": self.report,
            "other report": os.path.join(reports, "report-a2.md"),
            "other input": report_input_path(os.path.join(reports, "report-a2.md")),
            "dots": os.path.join(reports, "..", "..", "..", "app.py"),
            "dots after the name": os.path.join(self.own, "..", "report-a2.md.in"),
            "linked folder": os.path.join(reports, "up", "app.py"),
            "linked file": os.path.join(reports, "link.md.in"),
            "scratch of another stage": os.path.join(self.root, ".work", "s2", "tmp", "x.py"),
            "scratch folder itself": os.path.join(self.root, ".work", "s", "tmp"),
            "a name that starts like scratch": os.path.join(self.root, ".work", "s", "tmpx", "x.py"),
            "out of scratch by dots": os.path.join(self.root, ".work", "s", "tmp", "..", "TASKS.md"),
            "out of scratch by a linked folder": os.path.join(self.scratch, "up", "app.py"),
            "out of scratch by a linked file": os.path.join(self.scratch, "app.py"),
            "the denial log": os.path.join(self.scratch, "denials.jsonl"),
            "a run log": os.path.join(self.scratch, "qrun-1-2.log"),
            "home form": "~/report-a1.md.in",
            "empty": "",
            "null byte": self.own + "\0",
        }


class ClaudeRouteTest(StageFiles):
    def run_guard(self, path, agent="tester", tool="Write", report=None, agent_type=None, stdin=None, guard=GUARD):
        """-> the finished hook process for a call of TOOL on PATH in a session of AGENT whose report is REPORT (default: its own)."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("PIPELINE_")}
        env |= session.report_env(agent, self.report) if report is None else {ENV_AGENT_KIND: agent, ENV_REPORT_FILE: report}
        call = {"tool_name": tool, "tool_input": {"file_path": path, "content": "x"}, "cwd": self.root}
        if agent_type:
            call["agent_type"] = agent_type
        text = json.dumps(call) if stdin is None else stdin
        return subprocess.run([sys.executable, "-I", guard], input=text, capture_output=True, text=True, timeout=60, env=env, cwd=self.root, check=False)

    def is_denied(self, *args, **kwargs) -> bool:
        done = self.run_guard(*args, **kwargs)
        self.assertEqual(done.returncode, 0, done.stderr)
        return bool(done.stdout) and json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_each_read_only_agent_writes_its_own_input_and_no_source_file(self):
        for agent in REPORT_ONLY_AGENTS:
            with self.subTest(agent):
                self.assertFalse(self.is_denied(self.own, agent))
                self.assertFalse(self.is_denied(self.own, agent, agent_type=agent))
                self.assertTrue(self.is_denied(self.source, agent))

    def test_an_old_generated_copy_is_held_to_the_same_rule(self):
        """REMOVE with HOST_AGENT_PREFIX: a leftover pl-<role> in a by-hand session has no report, so each write is denied."""
        for agent in REPORT_ONLY_AGENTS:
            with self.subTest(agent):
                self.assertFalse(self.is_denied(self.own, agent, agent_type=f"pl-{agent}"))
                self.assertTrue(self.is_denied(self.source, "", agent_type=f"pl-{agent}", report=""))
        self.assertTrue(self.is_denied(self.source, "", agent_type="pl-tester", report="", tool="Edit"))

    def test_every_other_path_is_denied(self):
        for name, path in self.denied.items():
            with self.subTest(name):
                self.assertTrue(self.is_denied(path))

    def test_its_own_scripts_go_to_the_stage_scratch_folder(self):
        for agent in REPORT_ONLY_AGENTS:
            for name in ("probe.py", "ex1/run.mjs"):
                with self.subTest(agent=agent, name=name):
                    self.assertFalse(self.is_denied(os.path.join(self.scratch, name), agent))
        self.assertTrue(self.is_denied(os.path.join(self.scratch, "probe.py"), report=""))

    def test_a_link_in_place_of_the_scratch_folder_is_denied(self):
        shutil.rmtree(self.scratch)
        os.symlink(self.root, self.scratch)
        self.assertTrue(self.is_denied(os.path.join(self.scratch, "app.py")))
        self.assertTrue(self.is_denied(os.path.join(self.scratch, "new.py")))

    def test_a_link_in_place_of_the_own_input_is_denied(self):
        os.symlink(self.source, self.own)
        self.assertTrue(self.is_denied(self.own))

    def test_an_unknown_report_path_denies_every_write(self):
        self.assertTrue(self.is_denied(self.own, report=""))
        self.assertTrue(self.is_denied(self.own, agent="", agent_type="tester"))  # an agent the lead starts by hand
        self.assertTrue(self.is_denied(self.own, agent="dev", agent_type="scout"))  # the report is the dev's, not the scout's

    def test_input_that_cannot_be_read_is_denied(self):
        for text in ("", "[]", "{}", json.dumps({"tool_name": "Write"}), json.dumps({"tool_name": "Write", "tool_input": {"file_path": 3}})):
            with self.subTest(text):
                self.assertTrue(self.is_denied("", stdin=text))

    def test_a_guard_that_crashes_denies(self):
        """A hook that exits 1 does not block the call, so each failure must exit 2: a broken import, by its kind, and an error in the check itself."""
        breaks = {
            "review_guard_rules.py": "raise ImportError('gone')",
            "cmd_guard.py": "def broken(:",
            "denial_log.py": "raise RuntimeError('boom')",
            "pipeline/report_guard.py": "def is_guarded(*_a):\n    raise KeyError('boom')\n",
            "pipeline/configuration/__init__.py": "raise ValueError('boom')",
        }
        for name, text in breaks.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                tools = Path(tmp, "tools")
                shutil.copytree(Path(GUARD).parent, tools, ignore=shutil.ignore_patterns("tests", "__pycache__"))
                (tools / name).write_text(text, encoding="utf-8")
                done = self.run_guard(self.source, guard=str(tools / "review_guard.py"))
                self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
                self.assertIn("review_guard", done.stderr)

    def test_only_the_merger_edits_files(self):
        self.assertFalse(self.is_denied(self.source, MERGER, tool="Edit"))
        self.assertTrue(self.is_denied(self.source, "tester", tool="Edit"))
        self.assertTrue(self.is_denied(self.source, MERGER, tool="NotebookEdit"))

    def test_other_agents_write_as_before(self):
        for agent in ("dev", "docs-writer", "researcher", "ux-reviewer", ""):
            with self.subTest(agent):
                self.assertFalse(self.is_denied(self.source, agent))


class VibeRouteTest(StageFiles):
    def why(self, path, agent="tester", tool=WRITE, report=None):
        scratch = os.path.join(self.root, ".work", "s", "tmp")
        call = {"tool_name": tool, "tool_input": {vibe_confine.PATH_KEYS[0]: path}}
        return vibe_confine.check(call, self.root, scratch, self.report if report is None else report, agent=agent)

    def test_only_the_own_input_may_be_written(self):
        for agent in REPORT_ONLY_AGENTS:
            with self.subTest(agent):
                self.assertEqual(self.why(self.own, agent), "")
                self.assertEqual(self.why(os.path.join(self.scratch, "probe.py"), agent), "")
        for name, path in self.denied.items():
            with self.subTest(name):
                self.assertNotEqual(self.why(path), "")

    def test_an_unknown_report_path_denies_and_other_agents_write_as_before(self):
        self.assertNotEqual(self.why(self.own, report=""), "")
        self.assertEqual(self.why(self.source, "dev"), "")
        self.assertEqual(self.why(self.source, MERGER, EDIT), "")

    def test_a_call_that_names_two_paths_is_denied(self):
        """Vibe may write the one the guard did not judge."""
        for agent in ("tester", "dev"):
            for tool in vibe_confine.WRITE_TOOLS:
                for first, second in ((self.own, self.source), (self.own, self.own), (self.own, None)):
                    with self.subTest(agent=agent, tool=tool, second=second):
                        call = {"tool_name": tool, "tool_input": dict(zip(vibe_confine.PATH_KEYS, (first, second), strict=True))}
                        self.assertIn("more than one path key", vibe_confine.check(call, self.root, self.root, self.report, agent=agent))

    def test_the_hook_of_a_session_names_its_agent(self):
        env = {**session.report_env("tester", self.report), ENV_SCRATCH_DIR: os.path.join(self.root, "scratch")}
        config = provider_vibe._confine_for(self.root, os.path.join(self.root, "home"), env, (), False, 0)
        hooks = Path(config).with_name(VIBE_HOOKS_NAME).read_text(encoding="utf-8")
        self.assertIn(f"{vibe_confine.AGENT_ARG}tester", hooks)
        self.assertNotIn(OUTPUT_ARG, hooks)


class AgentFilesTest(unittest.TestCase):
    def test_each_read_only_agent_has_the_write_tool_and_only_the_merger_an_edit_tool(self):
        for agent in REPORT_ONLY_AGENTS:
            with self.subTest(agent):
                tools = frontmatter_tools(AGENTS / f"{agent}.md")
                self.assertIn("Write", tools)
                self.assertEqual("Edit" in tools, agent == MERGER)


if __name__ == "__main__":
    unittest.main()
