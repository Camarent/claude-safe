"""orch retry --addendum: appends one dated block to the step's task file and sets the note; script steps refuse it; without the flag nothing changes."""

import argparse
import contextlib
import fcntl
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_orch, cli_orch_cmds, cli_retry

HEADING_RE = re.compile(r"^## ADDENDUM \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC$", re.M)


class RetryAddendum(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, True)
        os.makedirs(f"{self.t}/.work/s")
        with open(f"{self.t}/.work/s/task-1.md", "w", encoding="utf-8") as f:
            f.write("Test: true\n")
        with open(f"{self.t}/.work/s/orch.jsonl", "w", encoding="utf-8") as f:
            f.write(json.dumps({"ev": "report", "task": "task-1", "id": "a1", "role": "dev", "verdict": "BLOCKED", "reason": "x"}) + "\n")

    def task(self):
        with open(f"{self.t}/.work/s/task-1.md", encoding="utf-8") as f:
            return f.read()

    def log(self):
        with open(f"{self.t}/.work/s/orch.jsonl", encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def retry(self, step="task-1", note="", addendum=""):
        a = argparse.Namespace(cmd="retry", stage="s", dir=self.t, step=step, note=note, from_step="", addendum=addendum)
        with (
            mock.patch.object(cli_orch_cmds, "refresh_job"),
            mock.patch.object(cli_orch_cmds, "reset_fix_chain"),
            mock.patch.object(cli_orch_cmds, "_blocked_dev_is_green", return_value=False),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            cli_orch.cmd_reset(a)

    def test_addendum_appended_once_and_sets_note(self):
        self.retry(note="fix the import in agent-pipeline/tools/pipeline/cli_orch.py:523", addendum="Use the new helper, not the old one.")
        txt = self.task()
        self.assertTrue(txt.startswith("Test: true\n"))
        self.assertEqual(len(HEADING_RE.findall(txt)), 1)
        self.assertIn("Use the new helper, not the old one.", txt)
        ev = [e for e in self.log() if e["ev"] == "retry"][-1]
        self.assertEqual(ev["note"], "fix the import in agent-pipeline/tools/pipeline/cli_orch.py:523\nUse the new helper, not the old one.")

    def test_second_addendum_appends_again(self):
        self.retry(addendum="first hint")
        self.retry(addendum="second hint")
        txt = self.task()
        self.assertEqual(len(HEADING_RE.findall(txt)), 2)
        self.assertLess(txt.index("first hint"), txt.index("second hint"))

    def test_script_step_refuses_and_changes_nothing(self):
        before = self.task()
        log_before = self.log()
        with self.assertRaises(SystemExit) as cm:
            self.retry(step="final-test", addendum="anything")
        self.assertIn("no task file", str(cm.exception))
        self.assertEqual(self.task(), before)
        self.assertEqual(self.log(), log_before)

    def test_note_unchanged_without_flag(self):
        self.retry(note="only the note in agent-pipeline/tools/pipeline/cli_orch.py:523")
        self.assertNotIn("ADDENDUM", self.task())
        ev = [e for e in self.log() if e["ev"] == "retry"][-1]
        self.assertEqual(ev["note"], "only the note in agent-pipeline/tools/pipeline/cli_orch.py:523")


CFG = {"branch_work": "stage/{feature}", "branch_release": "master", "repo": ""}


class SyncStage(unittest.TestCase):
    """orch sync-stage: merges the release branch into the stage branch in a temp repo."""

    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, True)
        os.makedirs(f"{self.t}/.work/s")
        with open(f"{self.t}/.work/s/orch.jsonl", "w", encoding="utf-8") as f:
            f.write("")
        self.git("init", "-q", "-b", "master")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")
        self.git("config", "commit.gpgsign", "false")
        self.commit("f.txt", "base\n", "base")
        self.git("checkout", "-q", "-b", "stage/s")
        self.commit("g.txt", "stage work\n", "stage work")
        self.git("checkout", "-q", "master")

    def git(self, *args):
        r = subprocess.run(["git", "-C", self.t, *args], capture_output=True, text=True, check=False)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def commit(self, name, text, msg):
        with open(f"{self.t}/{name}", "w", encoding="utf-8") as f:
            f.write(text)
        self.git("add", name)
        self.git("commit", "-q", "-m", msg)

    def sync(self):
        a = argparse.Namespace(cmd="sync-stage", stage="s", name="", dir=self.t)
        with mock.patch.object(cli_retry, "project", return_value=CFG), contextlib.redirect_stdout(io.StringIO()):
            cli_retry.cmd_sync_stage(a)

    def test_clean_merge_brings_master_fix_to_stage(self):
        self.commit("f.txt", "fixed\n", "master fix")
        self.sync()
        self.assertEqual(self.git("show", "stage/s:f.txt"), "fixed")
        self.assertEqual(self.git("show", "stage/s:g.txt"), "stage work")
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD"), "master")

    def test_conflict_aborts_and_keeps_tip(self):
        self.git("checkout", "-q", "stage/s")
        self.commit("f.txt", "stage edit\n", "stage edit")
        self.git("checkout", "-q", "master")
        self.commit("f.txt", "master edit\n", "master edit")
        tip = self.git("rev-parse", "stage/s")
        with self.assertRaises(SystemExit) as cm:
            self.sync()
        self.assertIn("f.txt", str(cm.exception))
        self.assertEqual(self.git("rev-parse", "stage/s"), tip)
        merging = subprocess.run(["git", "-C", self.t, "rev-parse", "-q", "--verify", "MERGE_HEAD"], capture_output=True, check=False)
        self.assertNotEqual(merging.returncode, 0)  # the merge was aborted, not left half done
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD"), "master")

    def test_dirty_tree_refusal_names_git_error_not_conflicts(self):
        base = self.git("rev-parse", "master")
        self.commit("f.txt", "fixed\n", "master fix")
        self.git("checkout", "-q", "-b", "side", base)  # side has f.txt at base: the stage checkout keeps the local edit
        with open(f"{self.t}/f.txt", "w", encoding="utf-8") as f:
            f.write("local edit\n")
        with self.assertRaises(SystemExit) as cm:
            self.sync()
        msg = str(cm.exception)
        self.assertIn("overwritten", msg)
        self.assertNotIn("conflicts", msg)
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD"), "side")

    def test_merge_in_progress_is_not_aborted(self):
        self.git("checkout", "-q", "stage/s")
        self.commit("f.txt", "stage edit\n", "stage edit")
        self.git("checkout", "-q", "master")
        self.commit("f.txt", "master edit\n", "master edit")
        self.git("checkout", "-q", "stage/s")
        subprocess.run(["git", "-C", self.t, "merge", "--no-edit", "master"], capture_output=True, check=False)  # leaves a conflicting merge open
        self.git("rev-parse", "-q", "--verify", "MERGE_HEAD")
        with self.assertRaises(SystemExit) as cm:
            self.sync()
        msg = str(cm.exception)
        self.assertIn("already in progress", msg)
        self.assertNotIn("conflicts", msg)
        self.git("rev-parse", "-q", "--verify", "MERGE_HEAD")  # the merge state is still there

    def test_held_lock_refuses_and_changes_nothing(self):
        self.commit("f.txt", "fixed\n", "master fix")
        tip = self.git("rev-parse", "stage/s")
        fd = os.open(f"{self.t}/.work/s/wave.lock", os.O_RDWR | os.O_CREAT, 0o644)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.addCleanup(fcntl.flock, fd, fcntl.LOCK_UN)
        with self.assertRaises(SystemExit) as cm:
            self.sync()
        self.assertIn("refused", str(cm.exception))
        self.assertEqual(self.git("rev-parse", "stage/s"), tip)
        self.assertEqual(self.git("symbolic-ref", "--short", "HEAD"), "master")

    def test_detached_head_is_restored_not_left_on_stage(self):
        self.commit("f.txt", "fixed\n", "master fix")
        self.git("checkout", "-q", "--detach")
        detached = self.git("rev-parse", "HEAD")
        self.sync()
        self.assertEqual(self.git("show", "stage/s:f.txt"), "fixed")
        self.assertEqual(self.git("rev-parse", "HEAD"), detached)
        check = subprocess.run(["git", "-C", self.t, "symbolic-ref", "-q", "HEAD"], capture_output=True, check=False)
        self.assertNotEqual(check.returncode, 0)  # still detached, not on stage/s


if __name__ == "__main__":
    unittest.main()
