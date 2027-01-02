"""An input file an earlier attempt left (`<report>.in`) never reaches the next one: every session start removes it first."""

import json
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, feature_review, fixer_hook, plan_review, plan_run, routed_session, session
from pipeline import provider_vibe as pv
from pipeline.configuration import CLAUDE_PROVIDER, ENV_REPORT_FILE, ENV_SCRATCH_DIR, PLAN_REVIEW_REPORT_FILE, report_input_path
from tests.support.tmpdirs import tracked_mkdtemp
from tests.support.vibe_home import without_sign_in

# a fake model command: logs whether the input file is there when it starts, leaves one, then ends as the next word of the plan file says
FAKE = """#!{python} -I
import json, os, sys
source, log, plan = {source!r}, {log!r}, {plan!r}
with open(log, "a", encoding="utf-8") as f:
    f.write(json.dumps(os.path.exists(source)) + "\\n")
with open(source, "w", encoding="utf-8") as f:
    f.write("left over")
with open(plan, encoding="utf-8") as f:
    words = f.read().split()
with open(plan, "w", encoding="utf-8") as f:
    f.write(" ".join(words[1:]))
word = words[0] if words else "ok"
if word == "rate":
    sys.stderr.write("HTTP 429 rate limit exceeded\\n")
    sys.exit(1)
if word == "crash":
    sys.exit(2)
print(json.dumps({{"result": "You've hit your 5-hour limit \\u00b7 resets in 5 minutes" if word == "limit" else "ok"}}))
"""
ROUTE = {"provider": "vibe", "model": "m", "reasoning": "medium", "max_turns": 5, "time_limit": 60}


class StaleReportInputTest(unittest.TestCase):
    def setUp(self):
        without_sign_in(self)
        self.tmp = Path(tracked_mkdtemp(prefix="stale-input-")).resolve()
        self.log, self.plan = self.tmp / "log", self.tmp / "plan"
        env = mock.patch.dict(os.environ, {"PATH": f"{self.tmp}{os.pathsep}{os.environ['PATH']}", ENV_SCRATCH_DIR: str(self.tmp / "scratch")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(ENV_REPORT_FILE, None)

    def _stale(self, report, *words):
        """A stale input file beside REPORT, and the fake command whose sessions end with WORDS."""
        source = Path(report_input_path(str(report)))
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("stale", encoding="utf-8")
        self.plan.write_text(" ".join(words), encoding="utf-8")
        fake = self.tmp / "claude"
        fake.write_text(FAKE.format(python=sys.executable, source=str(source), log=str(self.log), plan=str(self.plan)), encoding="utf-8")
        fake.chmod(0o755)
        return (str(fake),)

    def _seen(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def _args(self):
        return claude.claude_args("dev", "haiku", None, "go", str(self.tmp))

    def test_each_run_of_the_usage_limit_loop_starts_without_it(self):
        report = self.tmp / "report-a1.md"
        self._stale(report, "limit", "ok")
        session.session(self._args(), str(self.tmp), 30, env_extra={ENV_REPORT_FILE: str(report)}, sleep=lambda _s: None, probe=lambda: True)
        self.assertEqual(self._seen(), [False, False])

    def test_vibe_retries_and_the_claude_fallback_start_without_it(self):
        report = self.tmp / "report-a1.md"
        fake = self._stale(report, "rate", "crash", "ok")
        vibe = {"vibe_cmd": fake, "sleep": lambda _s: None, "sandbox": None}  # the fake writes its log beside the checkout
        with mock.patch.object(routed_session, "_route_row", return_value=ROUTE):
            out = routed_session.session(self._args(), str(self.tmp), 60, env_extra={ENV_REPORT_FILE: str(report)}, vibe=vibe)
        self.assertEqual((out["provider"], self._seen()), (CLAUDE_PROVIDER, [False, False, False]))

    def test_an_outer_session_keeps_its_own_input(self):
        """A session an agent starts itself inherits the report variable of that agent: only the variables given for the run count."""
        report = self.tmp / "report-a1.md"
        fake = self._stale(report)
        with mock.patch.dict(os.environ, {ENV_REPORT_FILE: str(report)}):
            session.session(self._args(), str(self.tmp), 30)
            pv.run(ROUTE, "go", str(self.tmp), 30, {}, (), shape=claude.usage, vibe_cmd=fake)
        self.assertEqual(self._seen(), [True, True])

    def test_a_fixer_attempt_starts_without_it(self):
        report = self.tmp / "fixes" / "fix-a2.md"
        self._stale(report)
        fixer_hook.run_fixer_in(str(self.tmp))("s", ["a1", "a2"], [str(self.tmp / "fixes" / "fix-a1.md"), str(report)], "")
        self.assertEqual(self._seen(), [False])

    def test_each_round_of_a_feature_plan_review_starts_without_it(self):
        report = self.tmp / PLAN_REVIEW_REPORT_FILE
        self._stale(report)
        (self.tmp / "TASKS.md").write_text("# s\n", encoding="utf-8")

        def rounds(_kind, dispatch, _fix, **_options):
            dispatch("haiku", plan_review.KIND_TASK)
            dispatch("haiku", plan_review.KIND_TASK)
            return types.SimpleNamespace(verdict=plan_review.VERDICT_EMPTY, gaps=[], rounds=0, model="haiku")

        a = types.SimpleNamespace(dir=str(self.tmp), feature="f")
        with mock.patch.object(plan_review, "run_review", side_effect=rounds):
            feature_review.review(a, feature_review.PhasePlan("s", str(self.tmp), "p", 1), plan_review.KIND_TASK)
        self.assertEqual(self._seen(), [False, False])

    def test_the_review_of_a_planner_run_starts_without_it(self):
        self._stale(self.tmp / PLAN_REVIEW_REPORT_FILE)
        (self.tmp / "TASKS.md").write_text("# s\n", encoding="utf-8")
        a = types.SimpleNamespace(dir=str(self.tmp), feature="f")
        with mock.patch.object(plan_run, "feature_dir", return_value=str(self.tmp)), mock.patch.object(plan_run, "step"):
            plan_run.review_plan(a, None, "haiku", "goal", 1, [])
        self.assertTrue(self._seen())
        self.assertNotIn(True, self._seen())


if __name__ == "__main__":
    unittest.main()
