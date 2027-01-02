"""A failed vibe run hands over to a claude session that really runs: on the work the vibe run left, without its report; and a session with no model turn
is never a DONE and never a rung of the dev ladder. Fake vibe and claude commands, no model."""

import json
import os
import subprocess
import sys
import time
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, cli_orch, cli_orch_verdicts, driver, exam_blocks, provider_vibe, routed_session, session_totals
from pipeline.audit_intake import intake_report
from pipeline.configuration import (
    BLOCKED,
    DEV,
    ENV_REPORT_FILE,
    ENV_SCRATCH_DIR,
    EV_RETRY,
    EV_SESSION_END,
    MISTRAL_LARGE,
    MODEL_SONNET,
    VIBE_FAILURE_TURN_CAP,
)
from pipeline.configuration.event_causes import CODE_NO_TURN
from pipeline.configuration.exam_batches import EXAM_LOOKS_KEY
from pipeline.configuration.step_texts import NO_REPORT_REASON, NO_TURN_REASON
from pipeline.configuration.verdicts import EXAMINER
from pipeline.report_input import set_aside
from pipeline.secret_mask import REMOVED
from pipeline.steps_history import history, sonnet_dev_dispatched
from pipeline.util import read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp
from tests.support.vibe_home import without_sign_in

CAP = 3
PLANTED = "sk-" + "a1" * 12  # has the shape of a key and opens nothing
ROUTE = {"provider": "vibe", "model": MISTRAL_LARGE, "reasoning": "medium", "max_turns": CAP, "time_limit": 60}
# a vibe run that commits, leaves a file, writes a DONE report and then uses its last turn: the run a54 of stage backlog-auto-20270101-144544
FAKE_VIBE = """
import json, os, subprocess, sys
args = sys.argv[1:]
git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
with open("work.txt", "w", encoding="utf-8") as f:
    f.write("vibe")
subprocess.run([*git, "add", "work.txt"], check=True)
subprocess.run([*git, "commit", "-qm", "vibe work"], check=True)
with open("loose.txt", "w", encoding="utf-8") as f:
    f.write("left")
with open(os.environ["{report}"], "w", encoding="utf-8") as f:
    f.write("VERDICT: DONE\\nby vibe\\n")
with open(os.path.join(args[args.index("--output-dir") + 1], "export.json"), "w", encoding="utf-8") as f:
    json.dump({{"usage": {{}}, "steps": {cap}, "result": ""}}, f)
"""
# a claude session that outlives the report grace, and only then writes its own report
FAKE_CLAUDE = """#!{python} -I
import json, os, sys, time
time.sleep({wait})
with open({log!r}, "w", encoding="utf-8") as f:
    json.dump({{"prompt": sys.argv[-1], "had_report": os.path.exists({report!r}), "work": os.path.exists("work.txt")}}, f)
with open({report!r}, "w", encoding="utf-8") as f:
    f.write("VERDICT: DONE\\nby claude\\n")
print(json.dumps({{"result": "done", "num_turns": 7, "total_cost_usd": 0.5}}))
"""


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)


class FallbackRunsTest(unittest.TestCase):
    def setUp(self):
        without_sign_in(self)
        self.tmp = Path(tracked_mkdtemp(prefix="fallback-")).resolve()
        self.repo, self.report, self.log = self.tmp / "repo", self.tmp / "report-a54.md", self.tmp / "claude.json"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        _git(self.repo, "commit", "-q", "--allow-empty", "-m", "base")
        vibe = self.tmp / "vibe.py"
        vibe.write_text(FAKE_VIBE.format(report=ENV_REPORT_FILE, cap=CAP), encoding="utf-8")
        fake = self.tmp / "claude"
        fake.write_text(FAKE_CLAUDE.format(python=sys.executable, wait=0.6, log=str(self.log), report=str(self.report)), encoding="utf-8")
        fake.chmod(0o755)
        env = mock.patch.dict(os.environ, {"PATH": f"{self.tmp}{os.pathsep}{os.environ['PATH']}"})
        patches: list[Any] = [env, mock.patch.object(claude, "POLL_S", 0.05), mock.patch.object(claude, "REPORT_GRACE_S", 0.1)]
        patches.append(mock.patch.object(routed_session, "_route_row", return_value=ROUTE))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.vibe: dict[str, Any] = {"vibe_cmd": (sys.executable, "-I", str(vibe)), "sandbox": None}

    def _run(self, role=DEV):
        env = {ENV_REPORT_FILE: str(self.report), ENV_SCRATCH_DIR: str(self.tmp / "scratch")}
        args = claude.claude_args(role, MODEL_SONNET, None, "THE TASK", str(self.repo))
        return routed_session.session(args, str(self.repo), 30, done_file=str(self.report), env_extra=env, role=role, tier=2, vibe=self.vibe)

    def test_the_done_report_of_a_capped_vibe_run_does_not_end_the_claude_session(self):
        out = self._run()
        self.assertEqual((out["vibe_failure_kind"], out["vibe_failed_turns"], out["turns"], out["cost_usd"]), (VIBE_FAILURE_TURN_CAP, CAP, 7, 0.5))
        self.assertIn("by claude", self.report.read_text(encoding="utf-8"))
        self.assertIn("by vibe", Path(f"{self.report}.earlier-1").read_text(encoding="utf-8"))
        self.assertFalse(json.loads(self.log.read_text(encoding="utf-8"))["had_report"])

    def test_claude_goes_on_from_the_work_vibe_left_and_is_told_what_it_is(self):
        self._run()
        seen = json.loads(self.log.read_text(encoding="utf-8"))
        self.assertTrue(seen["work"])
        for text in ("vibe work", "uncommitted: loose.txt", f"{self.report}.earlier-1", f"turn cap of {CAP} turns", "THE TASK"):
            self.assertIn(text, seen["prompt"])
        self.assertTrue(seen["prompt"].endswith("THE TASK"))

    def test_every_role_is_told_what_was_left_and_what_was_there_before(self):
        (self.repo / "mine.txt").write_text("x", encoding="utf-8")
        self._run("docs-writer")
        prompt = json.loads(self.log.read_text(encoding="utf-8"))["prompt"]
        for text in ("vibe work", "- uncommitted: loose.txt\n", "- uncommitted also before it: mine.txt\n"):
            self.assertIn(text, prompt)

    def test_no_secret_of_the_vibe_error_gets_into_the_prompt(self):
        vibe = Path(self.vibe["vibe_cmd"][-1])
        fail = f"\nsys.stderr.write('bad {PLANTED}, MISTRAL_API_KEY=abcdef')\nsys.exit(1)\n"
        vibe.write_text(vibe.read_text(encoding="utf-8") + fail, encoding="utf-8")
        self._run()
        prompt = json.loads(self.log.read_text(encoding="utf-8"))["prompt"]
        self.assertIn(REMOVED, prompt)
        for text in (PLANTED, "abcdef"):
            self.assertNotIn(text, prompt)

    def test_no_secret_in_a_commit_subject_or_a_file_name_gets_into_the_prompt(self):
        vibe = Path(self.vibe["vibe_cmd"][-1])
        other = PLANTED.replace("a1", "b2")
        text = vibe.read_text(encoding="utf-8").replace('"vibe work"', f'"vibe work {PLANTED}"').replace("loose.txt", f"{other}.txt")
        vibe.write_text(text, encoding="utf-8")
        self._run()
        prompt = json.loads(self.log.read_text(encoding="utf-8"))["prompt"]
        self.assertIn(f"vibe work {REMOVED}", prompt)
        self.assertIn(f"- uncommitted: {REMOVED}.txt", prompt)
        for secret in (PLANTED, other):
            self.assertNotIn(secret, prompt)

    def test_the_handover_masks_an_error_that_came_unmasked(self):
        failed = {"clean_failure": True, "error": f"bad {PLANTED}", "provider": "vibe", "model": MISTRAL_LARGE}
        args = routed_session._fallback_args(["claude", "THE TASK"], failed, "- commit x")
        self.assertIn(f"bad {REMOVED}", args[-1])
        self.assertNotIn(PLANTED, args[-1])

    def test_a_secret_that_the_cut_of_a_report_splits_is_masked_too(self):
        before = "x " * ((provider_vibe.ERROR_MAX - 10) // 2)
        self.report.write_text(before + PLANTED, encoding="utf-8")
        res = {"rc": 0, "seconds": 1, "err": "", "export": {}}
        out = provider_vibe._report_failure(ROUTE, res, {}, str(self.report), claude.usage)
        self.assertNotIn("sk-a1", str(out))

    def test_a_secret_that_a_cut_of_a_usage_limit_splits_is_masked_too(self):
        half = provider_vibe.ERROR_MAX // 2
        # the cut at the end, then the cut at the start
        for err in (
            f"usage limit {'x ' * ((provider_vibe.ERROR_MAX - 22) // 2)}{PLANTED}",
            f"{PLANTED} {'x ' * ((half - 14) // 2)}usage limit",
        ):
            out = provider_vibe._failed_run(ROUTE, {"rc": 1, "seconds": 1, "err": err, "export": None}, 0, claude.usage)
            self.assertEqual(out["failure_kind"], provider_vibe.USAGE_LIMIT)
            for part in ("sk-a1", "a1a1"):
                self.assertNotIn(part, out["error"])

    def test_a_secret_that_the_cut_of_the_error_splits_is_masked_too(self):
        vibe = Path(self.vibe["vibe_cmd"][-1])
        before = "x " * ((provider_vibe.ERROR_MAX - 10) // 2)  # the cut falls inside the secret
        vibe.write_text(f"import sys\nsys.stderr.write({before + PLANTED!r})\nsys.exit(1)\n", encoding="utf-8")
        with mock.patch.object(provider_vibe, "VIBE_RETRIES", 0):
            out = provider_vibe.run(ROUTE, "x", str(self.repo), 30, {ENV_SCRATCH_DIR: str(self.tmp / "scratch")}, {}, shape=claude.usage, **self.vibe)
        self.assertNotIn("sk-a1", str(out))

    def test_a_vibe_time_limit_without_an_export_keeps_the_report_it_wrote(self):
        vibe = Path(self.vibe["vibe_cmd"][-1])
        vibe.write_text(vibe.read_text(encoding="utf-8").split("with open(os.path.join(args")[0] + "sys.exit(3)\n", encoding="utf-8")
        out = self._run()
        self.assertEqual((out["turns"], out["provider"]), (0, "vibe"))
        d = {"id": "a54", "agent": DEV, "role": DEV, "task": "task-1", "model": MODEL_SONNET}
        c = types.SimpleNamespace(dir=str(self.tmp), stage="s", w=str(self.tmp), log=str(self.tmp / "orch.jsonl"))
        driver._fill_report(c, d, out, str(self.report), False)
        self.assertIn("by vibe", self.report.read_text(encoding="utf-8"))

    def test_a_closed_claude_session_without_a_transcript_keeps_its_start(self):
        out = claude.usage({"is_error": False, "result": "closed", "session_id": "gone", "started": 12.5})
        self.assertEqual((out["turns"], out["started"]), (0, 12.5))

    def test_each_attempt_keeps_its_report(self):
        for n in (1, 2):
            self.report.write_text(f"VERDICT: DONE\n{n}\n", encoding="utf-8")
            set_aside(str(self.report))
        self.assertEqual([Path(f"{self.report}.earlier-{n}").read_text(encoding="utf-8").split()[-1] for n in (1, 2)], ["1", "2"])

    def test_the_report_of_an_earlier_try_is_gone_before_vibe_starts(self):
        self.report.write_text("VERDICT: DONE\nolder\n", encoding="utf-8")
        seen, vibe = self.tmp / "seen.txt", Path(self.vibe["vibe_cmd"][-1])
        look = f"\nimport os\nwith open({str(seen)!r}, 'w', encoding='utf-8') as f:\n    f.write(str(os.path.exists(os.environ[{ENV_REPORT_FILE!r}])))\n"
        vibe.write_text(look + vibe.read_text(encoding="utf-8"), encoding="utf-8")
        self._run()
        self.assertEqual(seen.read_text(encoding="utf-8"), "False")

    def test_a_vibe_run_that_left_nothing_changes_no_prompt(self):
        failed = {"clean_failure": True, "error": "vibe rc=1", "provider": "vibe", "model": MISTRAL_LARGE}
        with mock.patch.object(provider_vibe, "run", return_value=failed):
            self._run()
        self.assertEqual(json.loads(self.log.read_text(encoding="utf-8"))["prompt"], "THE TASK")


class KilledSessionUsageTest(unittest.TestCase):
    def test_a_session_closed_before_its_result_has_the_turns_and_cost_of_its_transcript(self):
        projects = Path(tracked_mkdtemp(prefix="projects-"))
        (projects / "p").mkdir()
        used = {"input_tokens": 1_000_000, "output_tokens": 100_000, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
        rows = [{"type": "assistant", "message": {"id": f"m{i}", "model": "claude-sonnet-5-5", "usage": used}} for i in (1, 1, 2)]  # one answer, two records
        (projects / "p" / "abc.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        with mock.patch.object(session_totals, "CLAUDE_PROJECTS_DIR", str(projects)):
            out = claude.usage({"is_error": False, "result": "closed", "session_id": "abc"})
        self.assertEqual((out["turns"], out["cost_usd"]), (2, 6.0))

    def test_the_session_gets_the_id_its_transcript_is_found_by(self):
        seen = []

        args = claude.claude_args(DEV, MODEL_SONNET, None, "x")

        def popen(cmd, **_kw):
            seen.append(cmd)
            raise OSError("no such program")

        with mock.patch.object(claude.subprocess, "Popen", popen):
            out = claude.run_claude(args, tracked_mkdtemp(prefix="id-"), 5)
        (cmd,) = [c for c in seen if c[0] == "claude"]
        self.assertEqual(cmd[cmd.index("--session-id") + 1], out["session_id"])
        self.assertTrue(out["is_error"])


class NoTurnTest(unittest.TestCase):
    """driver._fill_report and the report intake for a session with 0 turns."""

    def setUp(self):
        self.tmp = Path(tracked_mkdtemp(prefix="no-turn-"))
        self.log, self.report = str(self.tmp / "orch.jsonl"), self.tmp / "report-a1.md"
        self.c = types.SimpleNamespace(dir=str(self.tmp), stage="s", w=str(self.tmp), log=self.log)
        self.d = {"ev": "dispatch", "id": "a1", "agent": DEV, "role": DEV, "task": "task-1", "model": MODEL_SONNET}

    def _verdict(self, used):
        with mock.patch.object(driver, "wip_commit"):
            driver._fill_report(self.c, self.d, {"result": "wave: closed", **used}, str(self.report), False)
        return cli_orch_verdicts.report_verdict(self.d, self.report.read_text(encoding="utf-8"), "a1")

    def test_zero_turns_is_never_done_whatever_report_stands_there(self):
        self.report.write_text("VERDICT: DONE\n", encoding="utf-8")
        self.assertEqual(self._verdict({"turns": 0}), (BLOCKED, NO_TURN_REASON))
        self.assertEqual([e["ev"] for e in read_jsonl(self.log)], [EV_SESSION_END])

    def test_a_report_that_the_session_wrote_itself_stands_without_a_turn_count(self):
        """A vibe run ended by its time limit before its export, and a claude session closed after its DONE whose transcript is missing."""
        for provider in ("vibe", "claude"):
            self.report.write_text("VERDICT: DONE\n", encoding="utf-8")
            self.assertEqual(self._verdict({"turns": 0, "started": time.time() - 5, "provider": provider})[0], "DONE", provider)

    def test_a_report_older_than_the_session_is_not_its_own(self):
        self.report.write_text("VERDICT: DONE\n", encoding="utf-8")
        self.assertEqual(self._verdict({"turns": 0, "started": time.time() + 60}), (BLOCKED, NO_TURN_REASON))

    def test_work_without_a_verdict_is_a_session_without_a_report(self):
        self.report.write_text("half a report\n", encoding="utf-8")
        self.assertEqual(self._verdict({"turns": 0, "started": time.time() - 5}), (BLOCKED, NO_REPORT_REASON))

    def test_a_commit_of_the_session_shows_that_it_worked(self):
        repo = self.tmp / "job"
        repo.mkdir()
        _git(repo, "init", "-q")
        _git(repo, "commit", "-q", "--allow-empty", "-m", "work")
        with mock.patch.object(driver, "_dev_job", return_value={"root": str(repo)}), mock.patch.object(driver, "session_cwd", return_value=str(repo)):
            self.assertEqual(self._verdict({"turns": 0, "started": time.time() - 5}), (BLOCKED, NO_REPORT_REASON))
            self.report.unlink()
            self.assertEqual(self._verdict({"turns": 0, "started": time.time() + 60}), (BLOCKED, NO_TURN_REASON))

    def test_a_report_copy_in_the_job_worktree_does_not_replace_the_text_of_the_driver(self):
        copy = self.tmp / "copy.md"
        copy.write_text("VERDICT: DONE\n", encoding="utf-8")
        args = types.SimpleNamespace(text="")
        with mock.patch.object(cli_orch, "_worktree_report", return_value=str(copy)):
            for used in ({"turns": 0}, {"turns": 0, "started": time.time() - 5}):
                self.report.write_text("half\n", encoding="utf-8")
                self._verdict(used)
                cli_orch._fill_report_file(args, self.d, str(self.report))
                self.assertNotIn("DONE", self.report.read_text(encoding="utf-8"))
            self.report.write_text("", encoding="utf-8")
            cli_orch._fill_report_file(args, self.d, str(self.report))
            self.assertIn("DONE", self.report.read_text(encoding="utf-8"))

    def test_a_byte_that_is_no_text_does_not_lose_the_session(self):
        fake = self.tmp / "claude"
        fake.write_text('#!/bin/sh\nprintf \'{"result": "a\\377b", "num_turns": 4}\'\n', encoding="utf-8")
        fake.chmod(0o755)
        with mock.patch.dict(os.environ, {"PATH": f"{self.tmp}{os.pathsep}{os.environ['PATH']}"}), mock.patch.object(claude, "POLL_S", 0.05):
            out = claude.run_claude(["claude", "-p", "x"], str(self.tmp), 20)
        self.assertEqual((out.get("num_turns"), out["result"]), (4, "a\ufffdb"))
        self.assertGreater(out["started"], 0)

    def test_a_session_with_turns_keeps_its_report(self):
        self.report.write_text("VERDICT: DONE\n", encoding="utf-8")
        self.assertEqual(self._verdict({"turns": 1})[0], "DONE")

    def _examined(self, rid):
        """-> (verdict, whether it runs again) of an examiner session of two entries that took no turn."""
        d = {"ev": "dispatch", "id": rid, "agent": EXAMINER, "role": EXAMINER, "task": "exam-s1", EXAM_LOOKS_KEY: {"audit-exam-L7": [], "audit-exam-L8": []}}
        with mock.patch.object(driver, "wip_commit"):
            driver._fill_report(self.c, d, {"result": "", "turns": 0}, str(self.report), False)
        body = self.report.read_text(encoding="utf-8")
        word, why = cli_orch_verdicts.report_verdict(d, body, rid)
        verdict, reason, _ = intake_report(str(self.tmp), "s", str(self.tmp), d, body, word, why, [])
        return verdict, cli_orch_verdicts.auto_retry(self.log, [d], d, reason)

    def test_an_examiner_session_is_judged_by_its_entry_reports_also_with_no_turn_counted(self):
        self.report.write_text("VERDICT: DONE\n", encoding="utf-8")
        self.assertEqual(self._examined("a1"), (BLOCKED, True))
        block = Path(exam_blocks.block_path(str(self.tmp), "a2", "audit-exam-L7"))
        block.parent.mkdir()
        block.write_text("VERDICT: CLEAN\n", encoding="utf-8")
        self.assertEqual(self._examined("a2"), ("DONE", False))

    def test_the_script_step_that_takes_an_entry_report_has_no_turns_and_keeps_it(self):
        self.report.write_text("VERDICT: CLEAN\n", encoding="utf-8")
        d = {"id": "a3", "agent": "script", "role": EXAMINER, "task": "audit-exam-L7"}
        driver._fill_report(self.c, d, {"result": "", "turns": 0}, str(self.report), False)
        self.assertEqual(self.report.read_text(encoding="utf-8"), "VERDICT: CLEAN\n")

    def test_a_blocked_that_the_pipeline_wrote_keeps_its_reason(self):
        self._verdict({"turns": 0, "result": "VERDICT: BLOCKED\nreview not started: x"})
        self.assertIn("review not started", self.report.read_text(encoding="utf-8"))

    def test_the_rung_is_not_counted_and_the_same_step_runs_once_more(self):
        evs = [
            {"ev": "dispatch", "id": "a0", "role": "script", "task": "task-1", "why": "test run"},
            {"ev": "report", "id": "a0", "role": "script", "task": "task-1", "verdict": "FAIL"},
            self.d,
            {"ev": "report", "id": "a1", "role": DEV, "task": "task-1", "verdict": BLOCKED, "reason": NO_TURN_REASON},
        ]
        self.assertTrue(cli_orch_verdicts.auto_retry(self.log, evs, self.d, NO_TURN_REASON))
        marker = read_jsonl(self.log)[-1]
        self.assertEqual((marker["ev"], marker["reason_code"]), (EV_RETRY, CODE_NO_TURN))
        mine = history([*evs, marker], "task-1")
        self.assertEqual([e["id"] for e in mine], ["a0", "a0"])
        self.assertFalse(sonnet_dev_dispatched(mine))
        self.assertFalse(cli_orch_verdicts.auto_retry(self.log, [*evs, marker], self.d, NO_TURN_REASON), "a second one is reported, not repeated")


if __name__ == "__main__":
    unittest.main()
