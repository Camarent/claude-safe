"""Which sessions may run their own script files: the one allow entry each gets, the folder behind it, and the brief that names the command."""

import contextlib
import fnmatch
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cmd_guard
import cs_backlog_loop
import review_guard
from pipeline import acceptance, claude, cli_feature, early_plan_recheck, feature_review, fixer_hook, plan_review, plan_run, scratch
from pipeline import session as session_mod
from pipeline.configuration import ARCHITECT, ENV_AGENT_KIND, ENV_REPORT_FILE, ENV_REVIEW_DIR, ENV_SCRATCH_DIR, FIXER, REVIEWER, SCRATCH_ENV
from pipeline.configuration.backlog import ENV_BACKLOG_BATCH
from pipeline.configuration.verdicts import PLAN_REVIEWER

OWN_SCRIPT = re.compile(r"`(python3 -I \S+/x\.py)`")
PHASE: dict[str, Any] = {"dir": "01-a", "name": "a", "goal": "g", "paths": ["src"], "done_when": "true", "depends": [], "tasks": 1}


def allowed(args):
    """-> every entry of the `--allowedTools` options of the claude ARGS, in order."""
    found, inside = [], False
    for word in args[: args.index("--")]:
        inside = word == "--allowedTools" or (inside and not word.startswith("--"))
        if inside and word != "--allowedTools":
            found.append(word)
    return found


class _Sessions(unittest.TestCase):
    """A project `root` (a git checkout) with the feature `f` and its phase 01-a; each `_run_*` starts the sessions of one call site."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = os.path.realpath(folder.name)
        self.root = os.path.join(self.base, "project")
        self.feature = os.path.join(self.root, ".work", "f")
        self.phase = os.path.join(self.feature, "phases", PHASE["dir"])
        os.makedirs(self.phase)
        subprocess.run(["git", "init", "-q", self.root], check=True, capture_output=True)
        for where in (self.feature, self.phase):
            Path(where, "TASKS.md").write_text("# f\n\n## Tasks\n", encoding="utf-8")
        Path(self.root, "goal.md").write_text("goal", encoding="utf-8")
        self.seen = []
        self.a = self.args(self.root)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in (ENV_SCRATCH_DIR, SCRATCH_ENV, ENV_REVIEW_DIR, ENV_AGENT_KIND, ENV_REPORT_FILE):
            os.environ.pop(name, None)
        for patch in (
            mock.patch.object(session_mod, "session", side_effect=self.session),
            mock.patch.object(cli_feature, "phase_ctx"),
            mock.patch.object(plan_review, "run_review", side_effect=self.review),
            mock.patch.object(plan_run, "check_now", return_value=(1, [])),
            mock.patch.object(plan_run.metrics, "session_line"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def args(self, root):
        return Namespace(dir=root, feature="f", usage="", prompt_file=os.path.join(root, "goal.md"), model="sonnet", dry_run=False, session=None)

    def session(self, args, *_args, **kw):
        self.seen.append((list(args), dict(kw.get("env_extra") or {})))
        return {"error": "x", "result": "", "denials": [], "cost_usd": 0, "seconds": 0}

    @staticmethod
    def review(kind, dispatch, fix, close=None, **_kw):
        report = dispatch("haiku", kind)
        fix(report)
        if close:
            close("haiku", ["GAP: x"])
        return plan_review.ReviewResult(plan_review.VERDICT_DONE)

    def ran(self, run):
        """-> (claude args, env) of each session that RUN started."""
        self.seen.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            run()
        return list(self.seen)

    def plan_phase(self, a):
        return lambda: cli_feature.plan_phase(a, PHASE)

    def phase_review(self, a):
        plan = feature_review.PhasePlan("f/01-a", os.path.join(a.dir, ".work", "f", "phases", PHASE["dir"]), cli_feature.plan_prompt(a, PHASE), 1)
        return lambda: feature_review.review(a, plan, plan_review.KIND_TASK)

    def sites(self):
        """-> name -> (the call, its stage folder, the agents of its sessions)."""
        a, c = self.a, plan_run.Ctx(plan_run.Run(stage="f", dir=self.root, session=None))
        prompt = plan_run.build_prompt(a, "sonnet", "goal")
        batch = {ENV_BACKLOG_BATCH: "f"}
        return {
            "fixer": (lambda: fixer_hook.run_fixer_in(self.root)("f", ["a1"], ["r.md"], ""), self.feature, {FIXER}),
            "phase plan": (self.plan_phase(a), self.phase, {PLAN_REVIEWER, ARCHITECT}),
            "phase review": (self.phase_review(a), self.phase, {PLAN_REVIEWER, ARCHITECT}),
            "replan": (lambda: early_plan_recheck._replan(a, self.phase, ["task-1"], ["a.py"]), self.phase, {ARCHITECT}),
            "plan": (lambda: plan_run.session(a, c, "sonnet", prompt, "plan"), self.feature, {ARCHITECT}),
            "plan review": (lambda: plan_run.review_plan(a, c, "sonnet", "goal", 1, []), self.feature, {PLAN_REVIEWER, ARCHITECT}),
            "backlog loop": (lambda: cs_backlog_loop._session_usage("Fix it.", Path(self.root), batch), self.feature, {FIXER}),
        }


class Entry(_Sessions):
    def test_each_session_gets_the_one_entry_and_nothing_else(self):
        for name, (run, stage, agents) in self.sites().items():
            sessions = self.ran(run)
            self.assertEqual({args[args.index("--agent") + 1] for args, _env in sessions}, agents, name)
            for args, _env in sessions:
                agent = args[args.index("--agent") + 1]
                with self.subTest(name, agent=agent):
                    before = allowed(claude.claude_args(agent, None, None, "p", self.root))
                    self.assertEqual(allowed(args), [*before, f"Bash(python3 -I {stage}/tmp/*)"])
                    self.assertTrue(os.path.isdir(f"{stage}/tmp"))

    def test_the_brief_gives_the_command_that_the_guards_and_the_entry_take(self):
        for name, (run, stage, _agents) in self.sites().items():
            for args, env in self.ran(run):
                agent = args[args.index("--agent") + 1]
                with self.subTest(name, agent=agent):
                    command = f"python3 -I {stage}/tmp/x.py"
                    self.assertEqual(OWN_SCRIPT.findall(args[-1]), [command])
                    self.assertTrue(any(fnmatch.fnmatchcase(f"Bash({command})", entry) for entry in allowed(args)[-1:]))
                    self.assertEqual(cmd_guard.verdict(command, agent=True), "")
                    for call in (
                        {"tool_name": "Write", "tool_input": {"file_path": f"{stage}/tmp/x.py"}},
                        {"tool_name": "Bash", "tool_input": {"command": command}},
                    ):
                        self.assertEqual(self.guard({**call, "cwd": self.root, "agent_type": agent}, env), "")

    def guard(self, call, env):
        """-> what the write and review guard prints for CALL of a session with ENV: "" lets it through."""
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stdin", io.StringIO(json.dumps(call))), contextlib.redirect_stdout(out):
            self.assertEqual(review_guard.main(), 0)
        return out.getvalue()

    def test_the_acceptance_reviewer_may_not_write_there_and_gets_no_entry(self):
        args, env = self.ran(lambda: acceptance.claude_reviewer(self.root, "f")("Check it."))[0]
        self.assertEqual(allowed(args), allowed(claude.claude_args(REVIEWER, None, None, "p", self.root)))
        self.assertEqual(OWN_SCRIPT.findall(args[-1]), [])
        call = {"tool_name": "Write", "tool_input": {"file_path": f"{self.feature}/tmp/x.py"}, "cwd": self.root, "agent_type": REVIEWER}
        self.assertIn("deny", self.guard(call, env))

    def test_a_dry_run_shows_the_entry_and_makes_no_folder(self):
        out = io.StringIO()
        self.a.dry_run = True
        with contextlib.redirect_stdout(out):
            self.assertEqual(plan_run.run(self.a), 0)
        self.assertIn(f"'Bash(python3 -I {self.feature}/tmp/*)'", out.getvalue())
        self.assertFalse(os.path.exists(f"{self.feature}/tmp"))

    def test_a_loop_session_without_a_batch_gets_none(self):
        args, _env = self.ran(lambda: cs_backlog_loop._session_usage("Fix it.", Path(self.root), {}))[0]
        self.assertEqual(args[-1], "Fix it.")
        self.assertEqual(allowed(args), allowed(claude.claude_args(FIXER, None, None, "p", self.root)))


class LinkedWorkFolder(_Sessions):
    """The early planner works in a code tree whose `.work` is a link to the one of the project: it may not write there with its Write tool."""

    def test_no_entry_and_no_advice_when_the_folder_is_outside_the_run(self):
        tree = os.path.join(self.base, "tree")
        os.makedirs(tree)
        os.symlink(os.path.join(self.root, ".work"), os.path.join(tree, ".work"))
        a = self.args(tree)
        for run in (self.plan_phase(a), self.phase_review(a)):
            for args, _env in self.ran(run):
                agent = args[args.index("--agent") + 1]
                with self.subTest(agent):
                    self.assertEqual(allowed(args), allowed(claude.claude_args(agent, None, None, "p", tree)))
                    self.assertEqual(OWN_SCRIPT.findall(args[-1]), [])
        self.assertFalse(os.path.exists(f"{self.phase}/tmp"))

    def test_the_folder_itself_is_no_link_out(self):
        os.symlink(self.base, f"{self.feature}/tmp")
        self.assertEqual(scratch.own_scratch(self.feature, self.root), "")
        self.assertEqual(scratch.made_scratch(self.feature, self.root), "")


if __name__ == "__main__":
    unittest.main()
