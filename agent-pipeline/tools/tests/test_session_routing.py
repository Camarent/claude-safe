"""The routed session sends a role to the claude command or to vibe by its route row; claude.session starts the claude command only; the run carries the session
function and the entry scripts (the composition root) are the only place that builds the routed one."""

import ast
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import claude, provider_vibe, providers, routed_session
from pipeline import session as session_mod
from pipeline.run import Run

CLAUDE_ROW = {"role": "dev", "tier": 2, "provider": "claude", "model": "", "effort": "", "max_turns": None, "budget": None, "timeout": None}
VIBE_ROW = {"role": "dev", "tier": 2, "provider": "vibe", "model": "mistral-large", "effort": "medium", "max_turns": 40, "budget": 0.5, "timeout": 900}
SESSION_ARGS = ["-p", "--model", "haiku", "--", "PROMPT"]
CLAIMED_CLAUDE = {"provider": "claude", "model": "haiku", "stopped": "", "fallback": None}
CLAIMED_VIBE = {"provider": "vibe", "model": "mistral-large", "clean_failure": False, "error": "", "stopped": ""}
FAILED_VIBE = {**CLAIMED_VIBE, "clean_failure": True, "error": "vibe config"}


class RoutedSession(unittest.TestCase):
    """The two runners the routed session chooses between are stubs: claude.session and its own vibe run."""

    def setUp(self):
        self.claude_path = mock.patch.object(session_mod, "session", return_value=CLAIMED_CLAUDE)
        self.vibe_path = mock.patch.object(routed_session, "_vibe_run", return_value=CLAIMED_VIBE)
        self.mock_claude = self.claude_path.start()
        self.mock_vibe = self.vibe_path.start()
        self.addCleanup(self.claude_path.stop)
        self.addCleanup(self.vibe_path.stop)

    def _route(self, row):
        patch = mock.patch.object(providers, "route", return_value=row)
        patch.start()
        self.addCleanup(patch.stop)

    def test_claude_row_runs_the_claude_path(self):
        self._route(CLAUDE_ROW)
        res = routed_session.session(SESSION_ARGS, "/cwd", role="dev", tier=2)
        self.assertEqual(res, CLAIMED_CLAUDE)
        self.mock_claude.assert_called_once()
        self.mock_vibe.assert_not_called()

    def test_a_session_without_a_role_runs_the_claude_path(self):
        res = routed_session.session(SESSION_ARGS, "/cwd")
        self.assertEqual(res, CLAIMED_CLAUDE)
        self.mock_vibe.assert_not_called()

    def test_vibe_row_runs_the_vibe_path(self):
        self._route(VIBE_ROW)
        res = routed_session.session(SESSION_ARGS, "/cwd", role="dev", tier=2)
        self.assertEqual(res, CLAIMED_VIBE)
        self.mock_vibe.assert_called_once()
        self.assertIs(self.mock_vibe.call_args.args[0], VIBE_ROW)
        self.mock_claude.assert_not_called()

    def test_a_clean_vibe_failure_reruns_on_claude(self):
        self._route(VIBE_ROW)
        self.mock_vibe.return_value = FAILED_VIBE
        res = routed_session.session(SESSION_ARGS, "/cwd", role="dev", tier=2)
        self.assertEqual(res["fallback"], "vibe-failed")
        self.mock_claude.assert_called_once()
        self.assertIsNone(self.mock_claude.call_args.kwargs.get("on_limit"), "the rerun of a failed vibe run has no second provider")

    def test_a_claude_usage_limit_runs_the_role_on_the_fallback_provider(self):
        self._route(CLAUDE_ROW)
        with mock.patch.object(providers, "fallback_route", return_value=VIBE_ROW):
            routed_session.session(SESSION_ARGS, "/cwd", role="dev", tier=2)
            on_limit = self.mock_claude.call_args.kwargs["on_limit"]
            res = on_limit({"result": "You've hit your limit"})
        self.assertEqual(res["fallback"], "usage-limit")
        self.assertIs(self.mock_vibe.call_args.args[0], VIBE_ROW)

    def test_no_fallback_row_leaves_the_usage_limit_to_claude(self):
        self._route(CLAUDE_ROW)
        with mock.patch.object(providers, "fallback_route", return_value=None):
            routed_session.session(SESSION_ARGS, "/cwd", role="dev", tier=2)
            self.assertIsNone(self.mock_claude.call_args.kwargs["on_limit"]({"result": "limit"}))


class ClaudeSessionIsClaudeOnly(unittest.TestCase):
    def test_claude_module_has_no_router_and_no_vibe(self):
        with open(claude.__file__, encoding="utf-8") as f:
            tree = ast.parse(f.read())
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
        for name in ("providers", "provider_vibe", "vibe_prompt", "vibe_guard", "routed_session"):
            self.assertNotIn(name, imported, f"claude.py must not import {name}: only routed_session.py holds the router and the vibe adapter")

    def test_only_the_composition_root_imports_the_routed_session(self):
        for dirpath, _, names in os.walk(os.path.join(TOOLS, "pipeline")):
            if os.sep + "tests" in dirpath:
                continue
            for name in names:
                if name.endswith(".py") and name != "routed_session.py":
                    with open(os.path.join(dirpath, name), encoding="utf-8") as f:
                        tree = ast.parse(f.read())
                    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
                    imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
                    imported |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
                    self.assertNotIn("routed_session", imported, f"{name}: only the entry scripts wave.py and plan.py build the routed session")


class SessionOf(unittest.TestCase):
    def test_a_run_without_a_session_gets_the_claude_only_session(self):
        self.assertIs(session_mod.session_of(Run()), session_mod.session)
        self.assertIs(session_mod.session_of(object()), session_mod.session)

    def test_a_run_with_a_session_gets_that_one(self):
        fake = mock.Mock()
        self.assertIs(session_mod.session_of(Run(session=fake)), fake)

    def test_the_session_is_found_where_a_patched_claude_session_is(self):
        replacement = mock.Mock(return_value={"provider": "claude"})
        with mock.patch.object(session_mod, "session", replacement):
            self.assertIs(session_mod.session_of(Run()), replacement)

    def test_the_entry_scripts_pass_the_routed_session_to_main(self):
        for name in ("wave.py", "plan.py"):
            with open(os.path.join(TOOLS, name), encoding="utf-8") as f:
                self.assertIn("session=partial(routed_session.session, sign_in=vibe_sign_in.kept)", f.read(), name)


class VibeRunReadDirs(unittest.TestCase):
    """_vibe_run hands the `.work` read dir of the claude args to provider_vibe.run as its read_dirs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = tmp.name
        self.work = os.path.join(self.cwd, ".work")
        os.mkdir(self.work)
        run = mock.patch.object(provider_vibe, "run", autospec=True, return_value=CLAIMED_VIBE)
        self.mock_run = run.start()
        self.addCleanup(run.stop)

    def test_the_work_add_dir_reaches_provider_vibe_as_the_work_root(self):
        args = ["-p", "--add-dir", self.work, "--", "PROMPT"]
        routed_session._vibe_run(VIBE_ROW, args, self.cwd, 900, None, None)
        read_dirs = self.mock_run.call_args.kwargs["read_dirs"]
        self.assertIn(self.work, read_dirs)
        self.assertEqual(provider_vibe._work_root(read_dirs), self.work)

    def test_args_without_a_work_add_dir_leave_no_work_root(self):
        args = ["-p", "--add-dir", self.cwd, "--", "PROMPT"]
        routed_session._vibe_run(VIBE_ROW, args, self.cwd, 900, None, None)
        read_dirs = self.mock_run.call_args.kwargs["read_dirs"]
        self.assertEqual(provider_vibe._work_root(read_dirs), "")


if __name__ == "__main__":
    unittest.main()
