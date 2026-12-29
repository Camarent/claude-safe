"""--max-waves N is an alias of --max-dispatches N: the note line names both, the cap is the smaller of the given values,
the real and the blocked path stop with EXIT_LIMIT, and the dry run applies the same alias."""

import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, cli_wave, cli_wave_ask, driver, entry, pr_ops
from pipeline.configuration import EXIT_LIMIT
from tests.isolated import isolate_cwd
from tests.support.project import make_project
from tests.support.tmpdirs import tracked_mkdtemp

ALIAS = entry.alias_line("--max-waves 2", "--max-dispatches 2")


def _res(text="VERDICT: DONE"):
    return {
        "result": text,
        "num_turns": 3,
        "duration_ms": 2000,
        "total_cost_usd": 0.5,
        "is_error": False,
        "usage": {"input_tokens": 10, "output_tokens": 20, "cache_read_input_tokens": 30, "cache_creation_input_tokens": 40},
    }


def _heavy(*ids):
    """One decision with Sonnet dispatches: each is a Sonnet and Opus session."""
    return {
        "action": "dispatch",
        "dispatches": [{"id": i, "task": f"task-{i}", "role": "dev", "agent": "dev", "model": "sonnet", "prompt": f"do {i}"} for i in ids],
    }


def _quiet_patches(case: unittest.TestCase) -> None:
    """No real gate-env (uv) import and no real `gh pr list` in these wave-flow tests; undone at the end."""
    for patch in (
        mock.patch.object(cli_wave, "GATE_SMOKE_MODULES", ()),
        mock.patch.object(pr_ops, "stage_pr_merged", return_value=False),
    ):
        patch.start()
        case.addCleanup(patch.stop)


class MaxWavesAliasTest(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        _quiet_patches(self)
        self.d = tracked_mkdtemp()
        self.w = f"{self.d}/.work/s"
        os.makedirs(self.w)
        self.script: list[dict] = []
        self.claude: list = []
        for target, name, new in (
            (driver, "orch", self.fake_orch),
            (driver, "orch_inproc", self.fake_orch),
            (claude, "run_claude", self.fake_claude),
            (cli_wave_ask, "ask_text", lambda _a, msg, _known: msg),
        ):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def fresh_log(self) -> None:
        """Empty the stage log: the cap is counted from it, so each run starts from zero."""
        for name in ("orch.jsonl", "metrics.jsonl"):
            path = os.path.join(self.w, name)
            if os.path.exists(path):
                os.remove(path)

    def fake_orch(self, cmd, stage, stage_dir, *extra):
        if cmd == "next":
            answer = self.script.pop(0)
            with open(f"{self.w}/orch.jsonl", "a", encoding="utf-8") as fh:  # the real orch logs each dispatch; the driver recounts its limits from it
                for d in answer.get("dispatches", []):
                    fh.write(json.dumps({"ev": "dispatch", **{k: d.get(k) for k in ("id", "task", "role", "agent", "model")}}) + "\n")
            return answer
        return {"recorded": extra[1], "verdict": "DONE"}

    def fake_claude(self, args, cwd, timeout, done_file=None, env_extra=None, pgid_file=None):
        self.claude.append(args)
        return _res()

    def run_w(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli_wave.main(["run", "--stage", "s", "--dir", self.d, *extra])
        return rc, out.getvalue()

    def test_c1_prints_the_alias_line_naming_max_dispatches(self):
        self.script = [{"action": "done", "message": "ok"}]
        rc, out = self.run_w("--max-waves", "2")
        self.assertEqual(rc, 0)
        self.assertIn(ALIAS, out.splitlines())

    def test_c2_max_waves_acts_as_max_dispatches(self):
        self.script = [_heavy("a1"), _heavy("a2"), {"action": "done", "message": "ok"}]
        rc, out = self.run_w("--max-waves", "1")
        self.assertEqual(rc, EXIT_LIMIT)
        self.assertEqual(len(self.claude), 1)
        self.assertIn("limit: 1 Sonnet and Opus sessions (--max-dispatches)", out)

    def test_c2_both_given_the_smaller_applies(self):
        for extra in (("--max-waves", "3", "--max-dispatches", "1"), ("--max-waves", "1", "--max-dispatches", "3")):
            with self.subTest(extra=extra):
                self.claude.clear()
                self.fresh_log()
                self.script = [_heavy("b1"), _heavy("b2"), {"action": "done", "message": "ok"}]
                self.assertEqual(self.run_w(*extra)[0], EXIT_LIMIT)
                self.assertEqual(len(self.claude), 1)

    def test_c3_never_more_heavy_starts_than_the_old_round_count(self):
        self.script = [_heavy("c1", "c2", "c3"), {"action": "done", "message": "ok"}]  # one batch: the old rule let all three start
        rc, _out = self.run_w("--max-waves", "2")
        self.assertEqual(rc, EXIT_LIMIT)
        self.assertEqual(len(self.claude), 2)

    def test_c4_blocked_path_with_the_cap_used_up_exits_with_the_limit_code(self):
        self.script = [_heavy("d1"), {"action": "ask_main", "message": "stuck"}]
        rc, out = self.run_w("--max-waves", "1")
        self.assertEqual(rc, EXIT_LIMIT)
        self.assertEqual(len(self.claude), 1)
        self.assertIn("limit: 1 Sonnet and Opus sessions (--max-dispatches)", out)
        self.assertFalse(os.path.exists(os.path.join(self.w, "BLOCKED.md")))


class MaxWavesDryRunTest(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        _quiet_patches(self)

    def test_c5_dry_run_applies_the_alias_and_stops_at_the_limit(self):
        root = make_project(flags="no-retro")  # the real orch answers the dry walk
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"}):
            rc = cli_wave.main(["run", "--stage", "s", "--dir", root, "--dry-run", "--max-waves", "1"])
        self.assertEqual(rc, EXIT_LIMIT)
        self.assertIn(entry.alias_line("--max-waves 1", "--max-dispatches 1"), out.getvalue().splitlines())
        self.assertIn("limit: 1 Sonnet/Opus dispatches", out.getvalue())


if __name__ == "__main__":
    unittest.main()
