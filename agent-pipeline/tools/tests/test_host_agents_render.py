"""scripts/host_agents.render: frontmatter is kept (even when empty) and only /root/.claude is rewritten (no I/O)."""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS))
sys.path.insert(0, TESTS)
from repo_layout import pipeline_src, repo_root

ROOT = repo_root(__file__)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import host_agents as H
from pipeline.configuration.verdicts import REPORT_ONLY_AGENTS
from pipeline.vibe_guard import frontmatter_tools


class TestRender(unittest.TestCase):
    def test_empty_frontmatter_is_kept(self):
        text, _ = H.render("---\n---\nbody line\n", "/srv/u/.claude", "pl-")
        self.assertTrue(text.startswith("---\n---\n"), text)
        self.assertIn("body line", text)

    def test_frontmatter_name_prefixed(self):
        text, _ = H.render("---\nname: dev\n---\nbody\n", "/h", "pl-")
        self.assertEqual(text, "---\nname: pl-dev\n---\nbody\n")

    def test_no_frontmatter_unchanged_head(self):
        text, _ = H.render("body only\n", "/h", "pl-")
        self.assertEqual(text, "body only\n")

    def test_only_container_home_is_rewritten(self):
        body = "read /root/.claude/tools and /workspace/proj\n"
        home = "/srv/u/.claude"
        text, rep = H.render("---\nname: a\n---\n" + body, home, "pl-")
        self.assertIn(home + "/tools", text)
        self.assertIn("/workspace/proj", text)
        self.assertEqual(rep["paths"], 1)


INDEX = {
    "version": 1,
    "prefix": "cs-",
    "roots": {
        "home": {"container": "/root/.claude", "host": "@home"},
        "workspace": {"container": "/workspace", "host": "@projects_dir"},
        "projects_dir": {"side": "host", "host": "/proj"},
    },
    "commands": {"qrun": {"script": "tools/qrun.py"}},
}
AGENT = "---\nname: a\n---\nrun cs-qrun in /root/.claude and /workspace/x\n"


class TestRenderIndex(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.join(tmp.name, ".claude")
        os.makedirs(os.path.join(self.home, "bin"))
        self.wrapper = os.path.join(self.home, "bin", "cs-qrun")
        with open(self.wrapper, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n")
        with open(os.path.join(self.home, "paths.json"), "w", encoding="utf-8") as f:
            json.dump(INDEX, f)

    def test_host_render(self):
        text, rep = H.render(AGENT, self.home, "pl-", INDEX)
        self.assertIn(self.wrapper, text)
        self.assertIn("/proj/x", text)
        self.assertNotIn("/root/.claude", text)
        self.assertNotIn("/workspace", text)
        self.assertNotRegex(text.replace(self.wrapper, ""), r"cs-\w")
        self.assertEqual(rep["commands"], 1)

    def test_idempotent(self):
        once, _ = H.render(AGENT, self.home, "pl-", INDEX)
        twice, rep = H.render(once, self.home, "pl-", INDEX)
        self.assertEqual(once.replace("name: pl-a", "name: a"), twice.replace("name: pl-pl-a", "name: a"))
        self.assertEqual(rep["commands"], 0)

    def test_unknown_name_fails(self):
        with self.assertRaises(H.IndexError_):
            H.render("run cs-nope\n", self.home, "pl-", INDEX)

    def test_missing_wrapper_fails(self):
        os.remove(self.wrapper)
        with self.assertRaises(H.IndexError_):
            H.render(AGENT, self.home, "pl-", INDEX)


class TestRenderRealAgents(unittest.TestCase):
    """Every real agent renders for the host with the repo's .claude as home (no doubled paths, no container forms)."""

    def setUp(self):
        self.home = str(pipeline_src(__file__))
        self.index = H.cmdindex.load(self.home)
        self.projects = H.cmdindex.root(self.index, "projects_dir", "host", self.home)
        src = os.path.join(self.home, "agents")
        self.rendered = {}
        for fn in sorted(os.listdir(src)):
            if fn.endswith(".md"):
                with open(os.path.join(src, fn), encoding="utf-8") as f:
                    self.rendered[fn] = H.render(f.read(), self.home, "pl-", self.index)[0]
        self.assertTrue(self.rendered)

    def test_no_doubled_home_prefix(self):
        for fn, text in self.rendered.items():
            self.assertNotIn(self.home + self.home, text, fn)
            for line in text.split("\n"):
                for tok in re.findall(r"/\S*home\S*", line):
                    segs = tok.split("/")
                    self.assertLessEqual(segs.count("home"), 1, f"{fn}: {tok}")

    def test_no_container_forms_left(self):
        for fn, text in self.rendered.items():
            self.assertNotIn("/root/.claude", text, fn)
            self.assertIsNone(re.search(r"/workspace", text.replace(self.projects, "")), fn)
            self.assertIsNone(re.search(r"(?<![\w/.-])cs-[A-Za-z]", text), fn)
            # render drops every lp instruction line; inline `lp` spans in prose are rewritten (INLINE_LP, LP_SPAN)
            self.assertFalse([ln for ln in text.split("\n") if ln != H.NAV_LINE and H.LP_LINE.match(ln)], fn)

    def test_only_deliberate_lp_note_left(self):
        note = "(`lp` is a container tool and is not installed on this host.)"
        for fn, text in self.rendered.items():
            self.assertIsNone(re.search(r"\blp\b", text.replace(note, "")), fn)

    def test_home_wrappers_exist(self):
        pat = re.compile(re.escape(self.home) + r"/bin/cs-[\w-]+")
        for fn, text in self.rendered.items():
            for path in set(pat.findall(text)):
                self.assertTrue(os.path.isfile(path), f"{fn}: {path}")


class TestInlineLp(unittest.TestCase):
    def test_pl_dev_sentence_rewritten(self):
        src = "for a bug fix list every caller of the function you touch (`lp nav refs FILE SYMBOL`, exact; grep only to confirm literal text) and fix"
        out, _, _, _ = H.render_body(src, "/h")
        self.assertEqual(out, "for a bug fix list every caller of the function you touch (Grep for the symbol; read the matches) and fix")

    def test_catch_all_span(self):
        out, _, _, _ = H.render_body('Use `lp find "question"` before grep.', "/h")
        self.assertEqual(out, "Use Grep/Glob before grep.")

    def test_description_reworded(self):
        out, _, _, _ = H.render_body("a script made it with `lp`; read it.", "/h")
        self.assertEqual(out, "a script made it; read it.")


class WriteNeedsTheGuardTest(unittest.TestCase):
    """--apply gives a read-only agent the Write tool only where the hook that holds it to its own report runs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.claude = Path(tmp.name, ".claude")
        self.wrapper = self.claude / "bin" / "cs-review-guard"
        self.rule = self.claude / "tools" / "pipeline" / "report_guard.py"
        for path in (self.wrapper, self.rule):
            path.parent.mkdir(parents=True)
            path.write_text("#!/bin/sh\n", encoding="utf-8")
        self.wrapper.chmod(0o755)

    def tools(self, agent="tester", **settings):
        """-> the tools of AGENT as --apply installs it beside a settings.json that holds SETTINGS (none: no file)."""
        if settings:
            (self.claude / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(H.main(["--out", str(self.claude / "agents"), "--apply"]), 0)
        return frontmatter_tools(self.claude / "agents" / f"pl-{agent}.md")

    def hook(self, matcher="Edit|Write|NotebookEdit|Bash", command=None):
        command = command or f"command -v {self.wrapper} >/dev/null 2>&1 && exec {self.wrapper} || exit 2"
        return {"PreToolUse": [{"matcher": matcher, "hooks": [{"type": "command", "command": command}]}]}

    def test_with_the_hook_the_agent_keeps_write(self):
        for matcher in ("Edit|Write|NotebookEdit|Bash", "*", ""):
            with self.subTest(matcher):
                self.assertIn("Write", self.tools(hooks=self.hook(matcher)))

    def test_without_a_working_hook_every_read_only_agent_loses_write(self):
        for name, settings in {
            "no settings": {},
            "no hook": {"hooks": {}},
            "other tools": {"hooks": self.hook("Bash")},
            "other hook": {"hooks": self.hook(command="/usr/local/bin/snip hook")},
            "missing wrapper": {"hooks": self.hook(command="exec /nowhere/bin/cs-review-guard")},
            "hooks off": {"hooks": self.hook(), "disableAllHooks": True},
        }.items():
            for agent in REPORT_ONLY_AGENTS:
                with self.subTest(name, agent=agent):
                    self.assertNotIn("Write", self.tools(agent, **settings))
        self.assertIn("Write", self.tools("dev"))

    def test_a_guard_without_the_report_rule_does_not_count(self):
        self.rule.unlink()
        self.assertNotIn("Write", self.tools(hooks=self.hook()))

    def test_broken_settings_do_not_count(self):
        (self.claude / "settings.json").write_text("{", encoding="utf-8")
        self.assertNotIn("Write", self.tools())


if __name__ == "__main__":
    unittest.main()
