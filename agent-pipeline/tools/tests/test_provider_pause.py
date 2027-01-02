"""A provider whose usage is used up: its own failure kind without retries, a skip until the reset that a new driver keeps, and no ping-pong with claude."""

import contextlib
import io
import json
import os
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, metrics, provider_pause, provider_vibe, routed_session
from pipeline.configuration import ENV_SCRATCH_DIR, MISTRAL_LARGE, MODEL_HAIKU, PROVIDER_PAUSE_FILE, PROVIDER_PAUSE_S
from tests.support.routes import patch_settings
from tests.support.tmpdirs import tracked_mkdtemp
from tests.support.vibe_home import without_sign_in

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=UTC).timestamp()  # a Saturday
CLAUDE_ROW = ("dev", 2, "claude", "", "", None, None)
VIBE_ROW = ("dev", 2, "vibe", MISTRAL_LARGE, "medium", 40, 900)
DONE = {"is_error": False, "result": "done", "num_turns": 3}
LIMIT = {"is_error": True, "result": "You've hit your 5-hour limit · resets in 2 hours"}
# counts its starts; fails with the text in the file beside it, or answers when there is none
FAKE_VIBE = """
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "starts"), "a") as f:
    f.write("x")
if os.path.exists(os.path.join(here, "error")):
    sys.exit(open(os.path.join(here, "error")).read())
outdir = sys.argv[sys.argv.index("--output-dir") + 1]
with open(os.path.join(outdir, "export.json"), "w") as f:
    json.dump({"usage": {}, "steps": 1, "result": "VERDICT: DONE"}, f)
"""


class ResetTest(unittest.TestCase):
    def test_the_time_of_the_reset_is_read_in_the_forms_vibe_uses(self):
        for text, expected in (
            ("You're out of Vibe allowance. It resets on August 3, 2027.", datetime(2027, 8, 3, tzinfo=UTC)),
            ("Weekly Vibe limit reached, resets 4 Jan 14:30 UTC", datetime(2027, 1, 4, 14, 30, tzinfo=UTC)),
            ("limit reached, resets 1 Jan 14:30 UTC", datetime(2028, 1, 1, 14, 30, tzinfo=UTC)),
            ("limit reached, resets Mon 14:00 UTC", datetime(2027, 1, 4, 14, tzinfo=UTC)),
            ("limit reached, resets 14:00 UTC", datetime(2027, 1, 2, 14, tzinfo=UTC)),
            ("limit reached, resets 09:00 UTC", datetime(2027, 1, 3, 9, tzinfo=UTC)),
            ("resets in 2 hours 30 minutes", datetime(2027, 1, 2, 14, 30, tzinfo=UTC)),
            ("resets at 2027-01-02T15:00:00Z", datetime(2027, 1, 2, 15, tzinfo=UTC)),
        ):
            self.assertEqual(provider_pause.reset_at(text, NOW), expected.timestamp(), text)

    def test_no_time_or_one_that_is_over_or_wrong_is_none(self):
        for text in ("quota at 14:00", "it resets soon", "resets 2026-01-01", "resets 31 Feb 10:00 UTC", "resets 45:99", ""):
            self.assertIsNone(provider_pause.reset_at(text, NOW), text)


class LimitTest(unittest.TestCase):
    """routed_session.session with a stand-in for Vibe; only claude is a fake."""

    def setUp(self):
        without_sign_in(self)
        self.fake = Path(tracked_mkdtemp())
        (self.fake / "vibe.py").write_text(FAKE_VIBE)
        self.project, self.cwd = Path(tracked_mkdtemp()), tracked_mkdtemp()
        self.scratch = self.project / ".work" / "s" / "scratch"
        self.scratch.mkdir(parents=True)
        self.now, self.slept = NOW, []
        self.err = io.StringIO()
        self.route(VIBE_ROW)

    def route(self, *rows):
        patch_settings(self, PROVIDERS=("claude", "vibe"), PROVIDER_ROUTES=rows, PROVIDER_FALLBACK=(("claude", "vibe"),))

    def fails(self, text):
        (self.fake / "error").write_text(text)

    def starts(self):
        path = self.fake / "starts"
        return len(path.read_text()) if path.exists() else 0

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def session(self, *claude_results):
        vibe = {"vibe_cmd": (sys.executable, "-I", str(self.fake / "vibe.py")), "agent_tools": ("Read",), "sleep": self.slept.append, "sandbox": None}
        with mock.patch.object(claude, "run_claude", side_effect=list(claude_results)) as run, contextlib.redirect_stderr(self.err):
            res = routed_session.session(
                ["-p", "--model", MODEL_HAIKU, "--", "PROMPT"],
                self.cwd,
                60,
                role="dev",
                tier=2,
                vibe=vibe,
                env_extra={ENV_SCRATCH_DIR: str(self.scratch)},
                sleep=self.sleep,
                now=lambda: self.now,
            )
        return res, run.call_count

    def state(self):
        found = list(self.project.rglob(PROVIDER_PAUSE_FILE))
        return json.loads(found[0].read_text()) if found else None

    def test_a_used_up_plan_is_one_start_and_a_rerun_on_claude(self):
        for text in (
            "HTTP 402 Payment Required",
            "You're out of Vibe allowance.",
            "Your account has no credit left.",
            "Monthly Vibe limit reached",
            "HTTP 429: quota exceeded",
        ):
            with self.subTest(text):
                self.setUp()
                self.fails(text)
                res, runs = self.session(DONE)
                self.assertEqual((self.starts(), runs, self.slept), (1, 1, []))
                self.assertEqual((res["fallback"], res["vibe_failure_kind"]), ("vibe-failed", "usage_limit"))
                self.assertIn(text, res["vibe_failure_error"])
                self.assertEqual(self.state(), {"vibe": NOW + PROVIDER_PAUSE_S})

    def test_a_rate_limit_is_still_tried_again_and_pauses_nothing(self):
        self.fails("HTTP 429: Rate limit exceeded")
        res, _ = self.session(DONE)
        self.assertGreater(self.starts(), 1, res)
        self.assertNotEqual(res["vibe_failure_kind"], "usage_limit")
        self.assertIsNone(self.state())

    def test_the_next_sessions_skip_it_until_the_reset(self):
        self.fails("You're out of Vibe allowance. It resets on January 3, 2027.")
        self.session(DONE)
        (self.fake / "error").unlink()
        res, runs = self.session(DONE)
        self.assertEqual((self.starts(), runs, res["provider"], res["provider_skipped"]), (1, 1, "claude", "vibe"))
        self.assertNotIn("fallback", res)
        self.now = datetime(2027, 1, 3, tzinfo=UTC).timestamp()
        res, runs = self.session()
        self.assertEqual((self.starts(), runs, self.state()), (2, 0, {}))
        self.assertNotIn("provider_skipped", res)
        lines = [line for line in self.err.getvalue().splitlines() if "usage limit" in line and "failed cleanly" not in line]
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("sessions run on claude until", lines[0])
        self.assertIn("is tried again", lines[1])

    def test_both_at_their_limit_wait_for_claude_and_ask_vibe_once(self):
        self.route(CLAUDE_ROW, VIBE_ROW)
        self.fails("Out of credits")
        # the limit, then the probe that ends the wait, then the limit again and its probe, then the session
        res, runs = self.session(LIMIT, DONE, LIMIT, DONE, DONE)
        self.assertEqual((runs, self.starts(), res["provider"]), (5, 1, "claude"))
        self.assertTrue(self.slept)

    def test_a_vibe_route_at_its_limit_waits_when_claude_is_at_its_limit_too(self):
        self.fails("Out of credits")
        res, runs = self.session(LIMIT, DONE, DONE)
        self.assertEqual((runs, self.starts(), res["provider"]), (3, 1, "claude"))

    def test_a_broken_state_file_and_a_session_outside_a_work_folder_pause_nothing(self):
        pause = provider_pause.pause_of({ENV_SCRATCH_DIR: str(self.scratch)}, lambda: NOW)
        for text in ("{", "[]", '{"vibe": "x"}'):
            Path(pause.path).write_text(text)
            self.assertFalse(pause.active("vibe"))
        none = provider_pause.pause_of({}, lambda: NOW)
        none.start("vibe", "x")
        self.assertEqual((none.path, none.active("vibe")), ("", False))

    def test_the_metrics_row_names_the_skipped_provider(self):
        rec: dict[str, object] = {}
        metrics._add_optional(rec, {"provider_skipped": "vibe"}, "DONE", "")
        self.assertEqual(rec["provider_skipped"], "vibe")

    def test_only_a_run_that_failed_is_at_the_limit(self):
        export = {"result": "VERDICT: DONE"}
        for rc, given, hit in ((1, None, True), (0, export, False), (0, None, True), (3, None, False), (None, None, False)):
            res = {"rc": rc, "err": "usage limit", "export": given}
            self.assertEqual(bool(provider_vibe._usage_limit(res)), hit, (rc, given))


if __name__ == "__main__":
    unittest.main()
