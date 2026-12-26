"""The route a role at a tier runs on (e1.e1_event with providers.claude_row or providers.route): the claude row while an E1 Sonnet event holds, and the router's vibe rows otherwise."""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, driver, e1, provider_vibe, providers, routed_session
from pipeline import session as session_mod
from pipeline.configuration import (
    ARCHITECT,
    DEV,
    DOCS_WRITER,
    ENV_SCRATCH_DIR,
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    FAIL,
    FINAL_DOCS,
    FIX_PLAN,
    HAIKU_DEV_TRIES,
    KIND_FIX_PLAN,
    MODEL_HAIKU,
    MODEL_SONNET,
    PLAN_REVIEWER,
    REVIEWER,
    literals,
)


def dispatch(sid, role, model=MODEL_HAIKU, why=None):
    """Synthetic dispatch event of step SID."""
    return {"ev": EV_DISPATCH, "id": sid, "role": role, "model": model, "why": why}


def report(sid, role, verdict, file=""):
    """Synthetic report event of step SID."""
    return {"ev": EV_REPORT, "id": sid, "role": role, "verdict": verdict, "file": file}


def red_test_run(sid):
    """One red test run: its script dispatch then its FAIL report."""
    return [dispatch(sid, "script", why="test run: Test lines"), report(sid, "script", FAIL)]


class ProviderForTest(unittest.TestCase):
    def setUp(self):
        self._settings(PROVIDERS=("claude", "vibe"))

    def _settings(self, **values):
        """-> patch the settings the router reads: `values` win, the rest keep their defaults."""

        def fake(name):
            return values[name] if name in values else literals._SETTINGS[name][0]

        patch = mock.patch.object(providers, "tool_setting", side_effect=fake)
        patch.start()
        self.addCleanup(patch.stop)

    def _row(self, role, tier, mine):
        """-> the row production runs ROLE at TIER on: the claude row while an E1 event holds, else the router's row."""
        if e1.e1_event(role, mine) is not None:
            return providers.claude_row(role, tier)
        return providers.route(role, tier)

    def test_haiku_dev_takes_the_router_row(self):
        row = self._row("dev", 2, [])
        self.assertEqual(row, providers.route("dev", 2))
        self.assertEqual(row["provider"], "vibe")

    def test_sonnet_e1_dev_keeps_the_claude_row(self):
        mine = [dispatch(1, "dev")]
        for sid in range(2, 2 + HAIKU_DEV_TRIES):
            mine += red_test_run(sid)
        self.assertEqual(e1.model_for("dev", None, mine)[0], MODEL_SONNET)
        row = self._row("dev", 2, mine)
        self.assertEqual(row["provider"], "claude")
        self.assertEqual(row["model"], "")

    def test_sonnet_e1_escalate_keeps_the_claude_row(self):
        mine = [dispatch(1, "dev"), report(1, "dev", ESCALATE)]
        self.assertEqual(self._row("dev", 2, mine)["provider"], "claude")

    def test_role_outside_provider_routes_stays_claude(self):
        self.assertEqual(self._row("reviewer", None, [])["provider"], "claude")

    def test_router_decides_when_no_e1_event(self):
        self._settings(PROVIDERS=("claude",))
        self.assertEqual(self._row("dev", 2, [])["provider"], "claude")
        self.assertEqual(self._row("dev", 2, []), providers.route("dev", 2))


CLAUDE_ROW = ("dev", 2, "claude", "", "", None, None, None)
VIBE_ROW = ("dev", 2, "vibe", literals.MISTRAL_LARGE, "medium", 40, 0.50, 900)
SESSION_ARGS = ["-p", "--model", MODEL_HAIKU, "--", "PROMPT"]
LIMIT = {"is_error": True, "result": "You've hit your 5-hour limit · resets in 2 hours"}
DONE = {"is_error": False, "result": "done", "num_turns": 3}


def patch_settings(case, **values):
    """-> patch the settings the router reads for the test CASE: `values` win, the rest keep their defaults."""

    def fake(name):
        return values[name] if name in values else literals._SETTINGS[name][0]

    patch = mock.patch.object(providers, "tool_setting", side_effect=fake)
    patch.start()
    case.addCleanup(patch.stop)


def vibe_usage(clean=False, error="", stopped=""):
    """A usage dict as provider_vibe.run returns it, with the given failure."""
    return {"provider": "vibe", "model": literals.MISTRAL_LARGE, "clean_failure": clean, "error": error, "stopped": stopped}


class Clock:
    """A fake wait clock: sleep advances now."""

    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class SessionRouteTest(unittest.TestCase):
    def setUp(self):
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=(CLAUDE_ROW, VIBE_ROW), PROVIDER_FALLBACK=(("claude", "vibe"),))
        self.clock = Clock()
        self.sleep = mock.Mock(side_effect=self.clock.advance)

    def claude_runs(self, *results):
        patch = mock.patch.object(claude, "run_claude", side_effect=list(results))
        mocked = patch.start()
        self.addCleanup(patch.stop)
        return mocked

    def vibe_runs(self, result):
        patch = mock.patch.object(provider_vibe, "run", return_value=result)
        mocked = patch.start()
        self.addCleanup(patch.stop)
        return mocked

    def session(self, **kw):
        return routed_session.session(SESSION_ARGS, "/work", 60, sleep=self.sleep, now=self.clock.now, **kw)

    def test_no_role_runs_the_claude_path_with_its_provider_and_model(self):
        self.claude_runs(DONE)
        vibe = self.vibe_runs(vibe_usage())
        res = self.session()
        self.assertEqual((res["provider"], res["model"]), ("claude", MODEL_HAIKU))
        vibe.assert_not_called()

    def test_vibe_route_runs_provider_vibe_and_returns_its_usage(self):
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=(VIBE_ROW,))
        claude_run = self.claude_runs(DONE)
        vibe = self.vibe_runs(vibe_usage())
        res = self.session(role="dev", tier=2)
        self.assertEqual(res, vibe_usage())
        self.assertEqual(vibe.call_args.args[0]["provider"], "vibe")
        self.assertEqual(vibe.call_args.args[1], "PROMPT")
        claude_run.assert_not_called()

    def test_usage_limit_reruns_once_on_vibe_without_sleep(self):
        self._claude_route_with_vibe_row()
        claude_run = self.claude_runs(LIMIT, DONE)
        vibe = self.vibe_runs(vibe_usage())
        res = self.session(role="dev", tier=2)
        self.sleep.assert_not_called()
        self.assertEqual(claude_run.call_count, 1)
        vibe.assert_called_once()
        self.assertEqual(res["fallback"], "usage-limit")
        self.assertEqual(res["provider"], "vibe")

    def test_usage_limit_without_fallback_route_keeps_the_wait(self):
        self._claude_route_with_vibe_row(with_vibe_row=False)
        # the wait runs the probe after its first slice; the probe (a DONE answer) ends the wait, then the session runs again
        claude_run = self.claude_runs(LIMIT, DONE, DONE)
        vibe = self.vibe_runs(vibe_usage())
        res = self.session(role="dev", tier=2)
        self.sleep.assert_called_once()
        self.assertEqual(claude_run.call_count, 3)
        vibe.assert_not_called()
        self.assertNotIn("fallback", res)
        self.assertEqual(res["provider"], "claude")

    def test_vibe_clean_failure_reruns_once_on_claude(self):
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=(VIBE_ROW,))
        claude_run = self.claude_runs(DONE)
        self.vibe_runs(vibe_usage(clean=True, error="vibe rc=1"))
        res = self.session(role="dev", tier=2)
        claude_run.assert_called_once()
        self.assertEqual(res["fallback"], "vibe-failed")
        self.assertEqual(res["provider"], "claude")

    def test_vibe_time_limit_does_not_rerun(self):
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=(VIBE_ROW,))
        claude_run = self.claude_runs(DONE)
        self.vibe_runs(vibe_usage(stopped="time_limit"))
        res = self.session(role="dev", tier=2)
        claude_run.assert_not_called()
        self.assertNotIn("fallback", res)

    def test_vibe_diff_blocked_does_not_rerun(self):
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=(VIBE_ROW,))
        claude_run = self.claude_runs(DONE)
        self.vibe_runs(vibe_usage(error="BLOCKED: src/x.py"))
        res = self.session(role="dev", tier=2)
        claude_run.assert_not_called()
        self.assertNotIn("fallback", res)

    def _claude_route_with_vibe_row(self, with_vibe_row=True):
        """The dev row at tier 2 runs on claude; the vibe row stays for the usage-limit fallback when with_vibe_row."""
        routes = (CLAUDE_ROW, VIBE_ROW) if with_vibe_row else (CLAUDE_ROW,)
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=routes, PROVIDER_FALLBACK=(("claude", "vibe"),))


class RouteOfTest(unittest.TestCase):
    def test_haiku_dev_is_tier_one_and_sonnet_dev_tier_two(self):
        self.assertEqual(providers.route_of({"agent": "dev", "model": MODEL_HAIKU, "id": "t1-dev"}), ("dev", 1))
        self.assertEqual(providers.route_of({"agent": "dev", "model": MODEL_SONNET, "id": "t1-dev"}), ("dev", 2))

    def test_docs_and_plan_review_roles_have_no_tier(self):
        self.assertEqual(providers.route_of({"agent": "docs-writer", "model": MODEL_HAIKU, "id": "final-docs"}), ("final-docs", None))
        self.assertEqual(providers.route_of({"agent": "plan-reviewer", "model": MODEL_SONNET, "id": "plan-review"}), ("plan-reviewer", None))

    def test_fix_plan_architect_is_fix_plan_role(self):
        self.assertEqual(providers.route_of({"agent": "architect", "model": None, "id": "fix-plan-2"}), ("fix-plan", None))

    def test_other_dispatches_keep_the_claude_path(self):
        for agent, sid in (("reviewer", "t1-review"), ("sec-auditor", "sec"), ("architect", "plan"), ("script", "test-run")):
            self.assertEqual(providers.route_of({"agent": agent, "model": None, "id": sid}), (None, None), agent)


def step(agent, model, sid="t1-dev"):
    """A dispatch dict as run_one gets it: the agent, its model and step id."""
    return {"id": sid, "agent": agent, "model": model, "prompt": "PROMPT", "task": "task-1"}


class RunOneRouteTest(unittest.TestCase):
    """driver.run_one: the role and tier each dispatch hands claude.session (route_of). Only the workspace helpers are faked."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.c = SimpleNamespace(dir=td.name, stage="s", w=td.name)
        fakes = {
            "orch": lambda *a, **k: {},
            "session_cwd": lambda c, d: c.dir,
            "scratch_env": lambda c: {ENV_SCRATCH_DIR: c.w},
            "guard_env": lambda c, d: {},
            "dispatch_task": lambda c, d: "task-1",
            "review_begin": lambda c, task: "",
            "review_reset": lambda c, task: "",
            "review_root": lambda c, task: c.w,
            "_auditor_turns": lambda c, d: None,
            "save_audit_reply": lambda *a: None,
        }
        for name, fake in fakes.items():
            patch = mock.patch.object(driver, name, fake)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(claude, "claude_args", lambda *a, **k: list(a))
        patch.start()
        self.addCleanup(patch.stop)

    def role_of_session(self, d):
        """-> (role, tier) that claude.session got for dispatch d; the session is faked and answers DONE."""
        seen: dict[str, object] = {}

        def fake(args, cwd, done_file=None, env_extra=None, pgid_file=None, role=None, tier=None):
            seen.update(role=role, tier=tier)
            return DONE

        with mock.patch.object(session_mod, "session", fake):
            driver.run_one(self.c, d)
        return seen["role"], seen["tier"]

    def test_sonnet_dev_is_dev_tier_two(self):
        self.assertEqual(self.role_of_session(step(DEV, MODEL_SONNET)), (DEV, 2))

    def test_haiku_dev_is_dev_tier_one(self):
        self.assertEqual(self.role_of_session(step(DEV, MODEL_HAIKU)), (DEV, 1))

    def test_docs_writer_is_final_docs(self):
        self.assertEqual(self.role_of_session(step(DOCS_WRITER, MODEL_HAIKU, "final-docs")), (FINAL_DOCS, None))

    def test_plan_reviewer_is_plan_reviewer_role(self):
        self.assertEqual(self.role_of_session(step(PLAN_REVIEWER, MODEL_SONNET, "plan-review")), (PLAN_REVIEWER, None))

    def test_fix_plan_architect_is_fix_plan_role(self):
        # a real dispatch carries its dispatch id and the kind field, not a fix-plan step id
        fix_plan_dispatch = {**step(ARCHITECT, None, "a7"), "kind": KIND_FIX_PLAN}
        self.assertEqual(self.role_of_session(fix_plan_dispatch), (FIX_PLAN, None))

    def test_reviewer_and_auditors_pass_no_role(self):
        for agent in (REVIEWER, "sec-auditor", "arch-auditor"):
            self.assertEqual(self.role_of_session(step(agent, MODEL_SONNET, "t1-review")), (None, None), agent)


class RunOneVibeTest(unittest.TestCase):
    """driver.run_one with the routed session injected on the run: a vibe route runs the dispatch on vibe, no route runs it on claude."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.c = SimpleNamespace(
            dir=td.name, stage="s", w=td.name, session=routed_session.session
        )  # the composition root injects the routed session; the test does it by hand
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=(VIBE_ROW,), PROVIDER_FALLBACK=(("claude", "vibe"),))
        for name, fake in (("session_cwd", lambda c, d: c.dir), ("guard_env", lambda c, d: {}), ("orch", lambda *a, **k: {})):
            self._start(mock.patch.object(driver, name, fake))
        self._start(mock.patch.object(claude, "claude_args", lambda *a, **k: list(a)))
        self.claude_run = self._start(mock.patch.object(claude, "run_claude", return_value=DONE))
        self.vibe = self._start(mock.patch.object(provider_vibe, "run", return_value=dict(vibe_usage(), result="done")))

    def _start(self, patch):
        mocked = patch.start()
        self.addCleanup(patch.stop)
        return mocked

    def test_sonnet_dev_on_a_vibe_route_runs_on_vibe(self):
        driver.run_one(self.c, step(DEV, MODEL_SONNET))
        self.vibe.assert_called_once()
        self.claude_run.assert_not_called()

    def test_haiku_dev_has_no_route_and_runs_on_claude(self):
        driver.run_one(self.c, step(DEV, MODEL_HAIKU))
        self.vibe.assert_not_called()
        self.claude_run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
