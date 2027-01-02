"""provider_vibe: a no-verdict session that committed work (HEAD moved) is re-run once with the report-only note and the commit range; HEAD unchanged keeps the no-verdict note.
A re-run that still gives no report sets report_only_range so the claude fallback gets the report-only note too."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, providers, routed_session
from pipeline import provider_vibe as pv
from pipeline import session as session_mod
from pipeline.configuration import (
    ENV_REPORT_FILE,
    ENV_SCRATCH_DIR,
    MISTRAL_LARGE,
    VIBE_NO_VERDICT_NOTE,
    VIBE_REPORT_ONLY_CAP_S,
    VIBE_REPORT_ONLY_NOTE,
    VIBE_TIME_CAP_S,
)
from tests.support.tmpdirs import tracked_mkdtemp
from tests.support.vibe_home import without_sign_in


class NoteTextTest(unittest.TestCase):
    def test_the_rerun_notes_leave_the_report_form_to_the_assignment(self):
        """The assignment names the report command, which writes the VERDICT line itself: a note that asks for that line contradicts it."""
        for note in (VIBE_NO_VERDICT_NOTE, VIBE_REPORT_ONLY_NOTE):
            with self.subTest(note=note):
                self.assertIn("report as the assignment says", note)
                self.assertNotIn("VERDICT line", note)


ROUTE = {"model": MISTRAL_LARGE, "reasoning": "medium", "max_turns": 40, "time_limit": 900}
AGENT_TOOLS = ("Read", "Edit", "Bash", "Task")
NO_VERDICT = "notes, no verdict line\n"
VERDICT = "VERDICT: DONE\n"
GIT_USER = ("-c", "user.name=fake", "-c", "user.email=fake@example.invalid")

# fake vibe: call N writes the report SEQ[min(N, last)] = (text, commit) to the report env path; a commit makes an empty commit in the run's cwd
FAKE_VIBE = """
import json, os, subprocess, sys
args = sys.argv[1:]
outdir = args[args.index("--output-dir") + 1]
with open(args[args.index("--prompt-file") + 1], encoding="utf-8") as f:
    prompt = f.read()
counter = {counter!r}
n = int(open(counter).read()) if os.path.exists(counter) else 0
with open(counter, "w", encoding="utf-8") as f:
    f.write(str(n + 1))
with open({log!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"prompt": prompt}}) + "\\n")
text, commit = {seq!r}[min(n, len({seq!r}) - 1)]
if commit:
    subprocess.run(["git", *{git_user!r}, "commit", "-q", "--allow-empty", "-m", "work"], check=True)
export = {{"usage": {{"input_tokens": 1000, "cached_tokens": 200, "output_tokens": 100}}, "steps": 1, "result": "done", "tool_calls": []}}
with open(os.path.join(outdir, "export.json"), "w", encoding="utf-8") as f:
    json.dump(export, f)
target = os.environ[{report_env!r}]
os.makedirs(os.path.dirname(target), exist_ok=True)
with open(target, "w", encoding="utf-8") as f:
    f.write(text)
"""


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *GIT_USER, *args], check=True, capture_output=True, text=True).stdout.strip()


class ReportOnlyRerunTests(unittest.TestCase):
    def setUp(self):
        without_sign_in(self)
        self.tmp = tracked_mkdtemp(prefix="pv-ro-test-")
        self.log = os.path.join(self.tmp, "calls.jsonl")
        self.counter = os.path.join(self.tmp, "counter.txt")
        self.report = os.path.join(self.tmp, "reports", "report-a1.md")
        self.scratch = os.path.join(self.tmp, "scratch")
        self.cwd = os.path.join(self.tmp, "worktree")
        os.makedirs(self.cwd)
        git(self.cwd, "init", "-q")
        git(self.cwd, "commit", "-q", "--allow-empty", "-m", "base")
        self.sleeps = []

    def run_seq(self, seq):
        fake = os.path.join(self.tmp, "fake_vibe.py")
        Path(fake).write_text(FAKE_VIBE.format(counter=self.counter, log=self.log, seq=seq, report_env=ENV_REPORT_FILE, git_user=GIT_USER), encoding="utf-8")
        env = {ENV_REPORT_FILE: self.report, ENV_SCRATCH_DIR: self.scratch}
        return pv.run(ROUTE, "task prompt", self.cwd, 30, env, AGENT_TOOLS, shape=claude.usage, vibe_cmd=(sys.executable, "-I", fake), sleep=self.sleeps.append)

    def prompts(self):
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(line)["prompt"] for line in f if line.strip()]

    def test_a_committed_session_with_no_report_is_rerun_with_the_report_only_note_and_the_commit_range(self):
        base = git(self.cwd, "rev-parse", "HEAD")
        res = self.run_seq([(NO_VERDICT, True), (VERDICT, False)])
        rng = f"{base}..{git(self.cwd, 'rev-parse', 'HEAD')}"
        self.assertFalse(res["clean_failure"], res)
        prompts = self.prompts()
        self.assertEqual(len(prompts), 2, prompts)
        self.assertEqual(prompts[1], f"{VIBE_REPORT_ONLY_NOTE.format(range=rng)}\n\ntask prompt", prompts[1])
        self.assertNotIn(VIBE_NO_VERDICT_NOTE, prompts[1])
        self.assertNotIn("report_only_range", res)

    def test_an_uncommitted_session_with_no_report_keeps_the_no_verdict_note(self):
        res = self.run_seq([(NO_VERDICT, False), (VERDICT, False)])
        self.assertFalse(res["clean_failure"], res)
        prompts = self.prompts()
        self.assertEqual(len(prompts), 2, prompts)
        self.assertEqual(prompts[1], f"task prompt\n\n{VIBE_NO_VERDICT_NOTE}")
        self.assertNotIn("report_only_range", res)

    def test_a_report_only_rerun_that_still_gives_no_report_flags_the_commit_range(self):
        base = git(self.cwd, "rev-parse", "HEAD")
        res = self.run_seq([(NO_VERDICT, True), (NO_VERDICT, False)])
        rng = f"{base}..{git(self.cwd, 'rev-parse', 'HEAD')}"
        self.assertTrue(res["clean_failure"], res)
        self.assertIn("no VERDICT line", res["error"])
        self.assertEqual(res["report_only_range"], rng)
        self.assertEqual(len(self.prompts()), 2)

    def test_the_report_only_cap_is_smaller_than_the_full_cap(self):
        self.assertLess(VIBE_REPORT_ONLY_CAP_S, VIBE_TIME_CAP_S)


class ClaudeFallbackTests(unittest.TestCase):
    ROW = {"provider": "mistral", "model": MISTRAL_LARGE}

    def fallback_prompt(self, vibe_res):
        with (
            mock.patch.object(providers, "route", return_value=self.ROW),
            mock.patch.object(routed_session, "_vibe_run", return_value=vibe_res),
            mock.patch.object(session_mod, "session", return_value={}) as claude,
        ):
            routed_session.session(["--print", "task prompt"], "/cwd", role="dev", tier=2)
        return claude.call_args.args[0][-1]

    def test_a_report_only_failure_reruns_on_claude_with_the_report_only_note_in_front(self):
        prompt = self.fallback_prompt({"clean_failure": True, "error": "no VERDICT", "report_only_range": "a..b"})
        self.assertEqual(prompt, f"{VIBE_REPORT_ONLY_NOTE.format(range='a..b')}\n\ntask prompt")

    def test_a_plain_vibe_failure_reruns_on_claude_with_the_task_prompt_alone(self):
        self.assertEqual(self.fallback_prompt({"clean_failure": True, "error": "vibe rc=1"}), "task prompt")


if __name__ == "__main__":
    unittest.main()
