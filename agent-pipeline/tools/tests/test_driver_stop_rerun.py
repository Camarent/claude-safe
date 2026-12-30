"""A driver stop: the stop signal's name and number reach the session end reason and the driver's last output; a stopped session is never reported to orch; the next start re-runs it, its job worktree work committed as WIP first (fake sessions, a temp git repo)."""

import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude_proc, cli_wave, driver
from pipeline.configuration import EV_DISPATCH
from pipeline.configuration.step_texts import WIP_SUBJECT
from pipeline.configuration.verdicts import DEV
from pipeline.util import append_event

TASK = "task-1"
JOB_BRANCH = "job/stg-task-1"
DISPATCH = {"id": "a1", "agent": "dev", "role": DEV, "model": "haiku", "prompt": "p", "task": TASK}
IDENTITY = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _events(log):
    with open(log, encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _send_stop(signum):
    """Run the stop handler of SIGNUM as the kernel would call it (no real signal is sent)."""
    handler = signal.getsignal(signum)
    if not callable(handler):
        raise AssertionError(f"no stop handler installed for signal {signum}")
    try:
        handler(signum, None)
    except SystemExit:
        return
    raise AssertionError("stop handler did not end the driver")


class StopSignalNameTest(unittest.TestCase):
    def test_stop_names_the_signal_and_number_in_the_reason_and_last_output(self):
        err = io.StringIO()
        with unittest.mock.patch("sys.stderr", err), claude_proc.kill_on_signal():
            _send_stop(signal.SIGTERM)
            reason = driver.session_end_reason({"stopped": True})
        self.assertEqual(reason, "driver stopped by SIGTERM (15)")
        self.assertEqual(err.getvalue().splitlines()[-1], "driver: stop signal SIGTERM (15), killing live sessions")

    def test_reason_without_a_stop_signal_is_the_plain_driver_stopped(self):
        self.assertEqual(driver.session_end_reason({"stopped": True}), "driver stopped")


class StoppedSessionRerunTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        patcher = unittest.mock.patch.dict(os.environ, IDENTITY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.t = os.path.realpath(td.name)
        self.repo = os.path.join(self.t, "repo")
        os.mkdir(self.repo)
        _git(self.repo, "init", "-q")
        with open(os.path.join(self.repo, "tracked.txt"), "w", encoding="utf-8") as fh:
            fh.write("one\n")
        _git(self.repo, "add", "tracked.txt")
        _git(self.repo, "commit", "-q", "-m", "base")
        self.base = _git(self.repo, "rev-parse", "HEAD")
        _git(self.repo, "checkout", "-q", "-b", JOB_BRANCH)
        a_dir = os.path.join(self.t, "proj")
        os.makedirs(os.path.join(a_dir, ".wt", "stg"))
        with open(os.path.join(a_dir, ".wt", "stg", "manifest.json"), "w", encoding="utf-8") as fh:
            json.dump({TASK: {"branch": JOB_BRANCH, "base": self.base, "root": self.repo, "repos": {}}}, fh)
        self.w = os.path.join(a_dir, ".work", "stg")
        os.makedirs(self.w)
        self.log = os.path.join(self.w, "orch.jsonl")
        open(self.log, "w", encoding="utf-8").close()
        self.c = SimpleNamespace(dir=a_dir, stage="stg", w=self.w, log=self.log)
        # the dispatch row orch next writes before the driver starts the session
        append_event(self.log, {"ev": EV_DISPATCH, "id": DISPATCH["id"], "task": TASK, "role": DEV, "agent": "dev"})

    def job_commits(self):
        return _git(self.repo, "log", "--format=%s", f"{self.base}..{JOB_BRANCH}").splitlines()

    def test_stopped_session_is_not_reported_and_the_next_start_reruns_it_after_a_wip_commit(self):
        orch_calls = []

        def stopped_by_signal(*_args):
            with open(os.path.join(self.repo, "tracked.txt"), "w", encoding="utf-8") as fh:
                fh.write("two\n")
            with open(os.path.join(self.repo, "new.txt"), "w", encoding="utf-8") as fh:
                fh.write("new\n")
            _send_stop(signal.SIGTERM)  # the stop arrives while the session runs
            return {"stopped": True, "error": True, "result": "wave: driver stopped, session killed"}

        with (
            claude_proc.kill_on_signal(),
            unittest.mock.patch.object(driver, "_dev_session", stopped_by_signal),
            unittest.mock.patch.object(driver, "orch", lambda *a, **_k: orch_calls.append(a) or {}),
            unittest.mock.patch("sys.stderr", io.StringIO()),
        ):
            driver.run_one(self.c, dict(DISPATCH))

        # C2: the stopped session is never reported, by the driver or by hand
        self.assertEqual(orch_calls, [])
        ends = [e for e in _events(self.log) if e["ev"] == "session_end"]
        self.assertEqual([e["reason"] for e in ends], ["driver stopped by SIGTERM (15)"])
        # C3: the work of the cut session is a WIP commit before the re-run
        self.assertEqual(self.job_commits(), [WIP_SUBJECT.format(task=TASK)])
        self.assertEqual(_git(self.repo, "status", "--porcelain"), "")
        # the next start re-runs the dispatch
        self.assertEqual(cli_wave.recover_unreported(self.c), 1)
        retries = [e for e in _events(self.log) if e["ev"] == "retry"]
        self.assertEqual([(e["task"], e["stale"]) for e in retries], [(TASK, True)])


if __name__ == "__main__":
    unittest.main()
