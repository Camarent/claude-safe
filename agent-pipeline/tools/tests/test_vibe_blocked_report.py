"""A vibe run that ends 'vibe blocked' with no rerun on claude (the usage-limit fallback) leaves an ESCALATE report, so the driver retries and does not ask the lead."""

import json
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import driver, provider_vibe, providers, routed_session, vibe_guard, vibe_log
from pipeline import session as session_mod
from pipeline.configuration import (
    CLAUDE_PROVIDER,
    ENV_SCRATCH_DIR,
    EV_PROVIDER_FALLBACK,
    VIBE_BLOCKED_MARK,
    VIBE_LOG_TEXT_MAX,
    VIBE_REFUSAL_LOG,
    VIBE_TURN_CAP_MARK,
    WORK_DIR,
)
from tests.support.tmpdirs import tracked_mkdtemp
from tests.support.vibe_home import without_sign_in

ROW = {"role": "dev", "tier": 2, "provider": "vibe", "model": "m"}
BLOCKED = {"provider": "vibe", "clean_failure": True, "error": VIBE_BLOCKED_MARK + ": approvals", "result": VIBE_BLOCKED_MARK + ": approvals", "stopped": ""}


class BlockedReport(unittest.TestCase):
    def _limit_run(self, vibe_res):
        claude_session = mock.patch.object(session_mod, "session", return_value={"provider": CLAUDE_PROVIDER})
        route = mock.patch.object(providers, "route", return_value={**ROW, "provider": CLAUDE_PROVIDER})
        fb = mock.patch.object(providers, "fallback_route", return_value=ROW)
        vibe = mock.patch.object(routed_session, "_vibe_run", return_value=vibe_res)
        for p in (route, fb, vibe):
            p.start()
            self.addCleanup(p.stop)
        m = claude_session.start()
        self.addCleanup(claude_session.stop)
        routed_session.session(["-p"], "/cwd", role="dev", tier=2)
        return m.call_args.kwargs["on_limit"]({"result": "limit"})

    def test_blocked_fallback_run_writes_an_escalate_report(self):
        res = self._limit_run(BLOCKED)
        self.assertTrue(res["result"].startswith("VERDICT: ESCALATE\n"))
        self.assertIn(VIBE_BLOCKED_MARK, res["result"])
        self.assertEqual(res["fallback"], "usage-limit")

    def test_a_run_that_hits_max_turns_with_no_report_escalates_not_unreported(self):
        # fake vibe run: exit 0, an export with steps but no final answer (the turn cap), no report file
        capped = provider_vibe._outcome(
            {**ROW, "max_turns": 40}, {"seconds": 3, "rc": 0, "export": {"steps": 40}, "err": ""}, 0, "/cwd", provider_vibe.VibeOptions(shape=dict)
        )
        res = self._limit_run(capped)
        self.assertTrue(res["result"].startswith("VERDICT: ESCALATE\n"))
        self.assertIn(VIBE_TURN_CAP_MARK, res["result"])

    def test_a_good_fallback_run_is_unchanged(self):
        good = {"provider": "vibe", "clean_failure": False, "result": "done", "stopped": ""}
        self.assertEqual(self._limit_run(good)["result"], "done")

    def test_a_clean_non_blocked_failure_comes_back_unchanged(self):
        bad = {"provider": "vibe", "clean_failure": True, "error": "vibe config: boom", "result": "", "stopped": ""}
        res = self._limit_run(bad)
        self.assertEqual(res["result"], "")
        self.assertEqual(res["error"], "vibe config: boom")


class RefusalLogKept(unittest.TestCase):
    def test_every_refused_call_of_a_failed_vibe_run_is_kept_in_the_stage_folder_after_the_run_home_is_gone(self):
        # a stubbed blocked vibe run writes its refusals into its session home and answers 'vibe blocked'; the real run removes the home,
        # then the driver keeps every refusal in the stage folder, in full, tagged with the dispatch
        without_sign_in(self)
        stage = tracked_mkdtemp(prefix="stage-")
        os.makedirs(os.path.join(stage, WORK_DIR, "s"))
        cwd = tracked_mkdtemp(prefix="cwd-")
        scratch = os.path.join(tracked_mkdtemp(prefix="scratch-"), "scratch")
        env = mock.patch.dict(os.environ, {ENV_SCRATCH_DIR: scratch}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        long_command = "cat " + "x" * (VIBE_LOG_TEXT_MAX - 10)
        homes = []
        real_run = subprocess.run  # captured before the patch below replaces it

        def blocked_vibe(argv, **kw):
            # the git calls of the run (the HEAD read) go to the real git; the fake vibe writes the five refusals into its VIBE_HOME and the blocked answer into its output dir
            if argv[0] == "git":
                return real_run(argv, **kw)
            homes.append(kw["env"][vibe_guard.VIBE_HOME_ENV])
            outdir = argv[argv.index("--output-dir") + 1]
            with open(os.path.join(kw["env"][vibe_guard.VIBE_HOME_ENV], vibe_log.BLOCKED_LOG), "w", encoding="utf-8") as f:
                for i in range(5):
                    f.write(json.dumps({"tool": "file_system.bash", "command": f"{long_command}{i}", "why": "refused: " + "w" * 500}) + "\n")
            export = {
                "usage": {"input_tokens": 1000, "cached_tokens": 200, "output_tokens": 100},
                "steps": 4,
                "result": VIBE_BLOCKED_MARK + ": 5 tool calls needed an approval",
                "tool_calls": [],
            }
            with open(os.path.join(outdir, "export.json"), "w", encoding="utf-8") as f:
                json.dump(export, f)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        row = {**ROW, "reasoning": "medium", "max_turns": 40, "time_limit": 900}
        claude_session = mock.patch.object(session_mod, "session", return_value={"provider": CLAUDE_PROVIDER})
        route = mock.patch.object(providers, "route", return_value=row)
        run = mock.patch.object(provider_vibe.subprocess, "run", side_effect=blocked_vibe)
        for p in (claude_session, route, run):
            p.start()
            self.addCleanup(p.stop)
        usage = routed_session.session(["-p"], cwd, role="dev", tier=2)
        self.assertFalse(os.path.exists(homes[0]), "the real run must remove its session home")
        c = SimpleNamespace(dir=stage, stage="s")
        driver._count_fallback(c, {"id": "t-1"}, "dev", usage)
        kept_path = os.path.join(stage, WORK_DIR, "s", VIBE_REFUSAL_LOG)
        with open(kept_path, encoding="utf-8") as f:
            kept = [json.loads(line) for line in f if line.strip()]
        self.assertEqual(len(kept), 5)
        self.assertEqual(kept[4]["command"], f"{long_command}4")
        self.assertEqual(kept[4]["why"], "refused: " + "w" * 500)
        self.assertEqual({row["dispatch"] for row in kept}, {"t-1"})
        with open(os.path.join(stage, WORK_DIR, "s", "orch.jsonl"), encoding="utf-8") as f:
            event = [json.loads(line) for line in f if EV_PROVIDER_FALLBACK in line][0]
        self.assertEqual(event["refused_log"], kept_path)


if __name__ == "__main__":
    unittest.main()
