"""A clean failure of a non-claude provider that reran on claude is counted: the routed session names the failed provider, the driver writes one
provider_fallback event (provider, role) to the stage's orch.jsonl, and the feature retro prints the count per provider."""

import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # tools dir: the pipeline and retro packages
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pipeline import driver, providers, routed_session
from pipeline import session as session_mod
from pipeline.configuration import EV_PROVIDER_FALLBACK, ORCH_LOG, WORK_DIR
from retro import feature_retro

VIBE_ROW = {"role": "dev", "tier": 2, "provider": "vibe", "model": "mistral-large", "effort": "medium", "max_turns": 40, "budget": 0.5, "timeout": 900}
SESSION_ARGS = ["-p", "--model", "haiku", "--", "PROMPT"]
CLAIMED_CLAUDE = {"provider": "claude", "model": "haiku", "stopped": "", "fallback": None}
FAILED_VIBE = {"provider": "vibe", "model": "mistral-large", "clean_failure": True, "error": "vibe config", "stopped": ""}


class FailedProviderNamed(unittest.TestCase):
    """The routed session of a clean vibe failure carries the failed provider; claude.session and the vibe run are stubs."""

    def setUp(self):
        for patch in (
            mock.patch.object(session_mod, "session", return_value=CLAIMED_CLAUDE),
            mock.patch.object(routed_session, "_vibe_run", return_value=FAILED_VIBE),
            mock.patch.object(providers, "route", return_value=VIBE_ROW),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def test_clean_vibe_failure_names_the_failed_provider(self):
        res = routed_session.session(SESSION_ARGS, "/cwd", role="dev", tier=2)
        self.assertEqual(res["failed_provider"], "vibe")
        self.assertEqual(res["fallback"], "vibe-failed")

    def test_claude_result_names_no_failed_provider(self):
        with mock.patch.object(routed_session, "_vibe_run", return_value={**FAILED_VIBE, "clean_failure": False}):
            res = routed_session.session(SESSION_ARGS, "/cwd", role="dev", tier=2)
        self.assertNotIn("failed_provider", res)


class CountFallbackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.c = SimpleNamespace(dir=self.dir, stage="S")
        self.log = os.path.join(self.dir, WORK_DIR, "S", ORCH_LOG)
        self.d = {"id": "d-1"}

    def events(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def test_clean_failure_appends_one_event_with_provider_and_role(self):
        driver._count_fallback(self.c, self.d, "dev", {"fallback": "vibe-failed", "failed_provider": "vibe"})
        evs = self.events()
        self.assertEqual(len(evs), 1)
        self.assertEqual((evs[0]["ev"], evs[0]["provider"], evs[0]["role"], evs[0]["dispatch"]), (EV_PROVIDER_FALLBACK, "vibe", "dev", self.d["id"]))

    def test_claude_session_appends_nothing(self):
        driver._count_fallback(self.c, self.d, "dev", CLAIMED_CLAUDE)
        self.assertEqual(self.events(), [])

    def test_retro_prints_the_count_per_provider(self):
        feature = os.path.join(self.dir, WORK_DIR, "F")
        phase = os.path.join(feature, "phases", "p1")
        os.makedirs(phase)
        log = os.path.join(phase, ORCH_LOG)
        with open(log, "w", encoding="utf-8") as f:
            for prov in ("vibe", "vibe", "mistral"):
                f.write(json.dumps({"ev": EV_PROVIDER_FALLBACK, "provider": prov, "role": "dev"}) + "\n")
        self.assertEqual(feature_retro.fallback_lines(feature, self.dir), ["provider fallback failed: mistral 1, vibe 2"])


class DevSessionCountsFallback(unittest.TestCase):
    """driver._dev_session wires the counter into the real dev session: the injected session's usage names the failed provider, and one
    provider_fallback event lands in the stage orch.jsonl. Only the workspace helpers (cwd, scratch, guard env, output env) are faked."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.c = SimpleNamespace(dir=self.dir, stage="S", w=self.dir, log=os.path.join(self.dir, WORK_DIR, "S", ORCH_LOG))
        self.log = os.path.join(self.dir, WORK_DIR, "S", ORCH_LOG)
        self.d = {"id": "d-1", "agent": "dev", "model": "haiku"}
        for name, fake in (("session_cwd", lambda c, d: c.dir), ("scratch_env", lambda c: {}), ("guard_env", lambda c, d: {}), ("output_env", lambda c, d: {})):
            self.enterContext(mock.patch.object(driver, name, fake))

    def events(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def test_dev_session_appends_one_provider_fallback_event(self):
        self.c.session = lambda *a, **k: {"failed_provider": "vibe", "fallback": "vibe-failed", "stopped": ""}
        u = driver._dev_session(self.c, self.d, "report.md", SESSION_ARGS)
        self.assertEqual(u["failed_provider"], "vibe")
        evs = self.events()
        self.assertEqual(len(evs), 1)
        self.assertEqual((evs[0]["ev"], evs[0]["provider"], evs[0]["role"], evs[0]["dispatch"]), (EV_PROVIDER_FALLBACK, "vibe", "dev", self.d["id"]))

    def test_dev_session_without_a_failed_provider_appends_nothing(self):
        self.c.session = lambda *a, **k: dict(CLAIMED_CLAUDE)
        driver._dev_session(self.c, self.d, "report.md", SESSION_ARGS)
        self.assertEqual(self.events(), [])

    def test_after_one_fix_plan_lost_to_the_turn_cap_the_next_runs_on_claude(self):
        """Both audit fix plans of the batch of 2027-01-01 ended at the turn cap of the other provider and ran again on claude."""
        roles = []
        plan = {"id": "p-1", "agent": "architect", "model": "sonnet", "step": "fix-plan-1", "task": "fix-plan-1"}

        def session(*_args, **keys):
            roles.append(keys.get("role"))
            return {"failed_provider": "vibe", "fallback": "vibe-failed", "vibe_failure_kind": kinds.pop(0), "stopped": ""} if kinds else dict(CLAIMED_CLAUDE)

        self.c.session = session
        for kinds, want in ((["transient"], ["fix-plan", "fix-plan"]), (["turn_cap"], ["fix-plan", None])):
            with self.subTest(kinds), mock.patch.object(driver, "route_of", return_value=("fix-plan", None)):
                roles.clear()
                driver._dev_session(self.c, plan, "report.md", SESSION_ARGS)
                driver._dev_session(self.c, {**plan, "id": "p-2"}, "report.md", SESSION_ARGS)
                self.assertEqual(roles, want)


if __name__ == "__main__":
    unittest.main()
