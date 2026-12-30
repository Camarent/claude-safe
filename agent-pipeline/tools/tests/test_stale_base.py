"""A red check on a job branch behind its stage: the driver rebases the branch and runs the checks again, with no dev session and no question."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import taskgates
from pipeline import cli_orch, retry_note, steps, steps_history, worktree, worktree_merge
from pipeline.configuration import JOB_CHECK_WHY, RELATED_TESTS_WHY, TASK_GATES_WHY, TEST_RUN_WHY
from tests.support.gitrepo import fresh_repo, git
from tests.support.tmpdirs import tracked_mkdtemp

STAGE, TID = "s", "task-1"
TASK = {"id": TID, "owner_sonnet": False, "review_sonnet": False}
GATE = "test -f fixed && ! grep -qs bad b.py"  # red on an old base, and red for the dev's own fault
IDENT = {f"GIT_{who}_{key}": value for who in ("AUTHOR", "COMMITTER") for key, value in (("NAME", "t"), ("EMAIL", "t@t"))}


class StaleBaseTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {**IDENT, "PIPELINE_NO_LEADS": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.d = tracked_mkdtemp()
        self.main = Path(self.d, "main")
        self.w = Path(self.d, ".work", STAGE)
        self.w.mkdir(parents=True)
        cfg = {"repo": "main", "branch_work": "dev", "worktrees": True, "gate": False, "testrun": True, "qualityrun": False}
        Path(self.d, "pipeline.json").write_text(json.dumps({**cfg, "gates": [{"name": "fixed", "cmd": GATE}]}), encoding="utf-8")
        fresh_repo(str(self.main), "dev")
        self.commit(self.main, "a.py", "x = 1\n")
        (self.w / f"{TID}.md").write_text("Predicted paths: b.py\nTest: true\n", encoding="utf-8")
        self.job = Path(worktree.create(self.d, STAGE, TID)["root"])
        self.addCleanup(worktree_merge.remove, self.d, STAGE, TID, True)
        self.commit(self.job, "b.py", "y = 1\n")
        self.a = SimpleNamespace(stage=STAGE, dir=self.d)
        self.n = 0

    def commit(self, repo, name, text):
        Path(repo, name).write_text(text, encoding="utf-8")
        git(str(repo), "add", name)
        git(str(repo), "commit", "-qm", name)

    def events(self):
        log = self.w / "orch.jsonl"
        return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    def step(self, role, text, why=None):
        """One dispatch of ROLE and its report TEXT, recorded as the driver records it. -> the dispatch id."""
        self.n += 1
        i = f"a{self.n}"
        agent = "script" if role == "script" else role
        with (self.w / "orch.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ev": "dispatch", "id": i, "task": TID, "agent": agent, "role": role, "model": None if why else "haiku", "why": why}) + "\n")
        a = SimpleNamespace(stage=STAGE, dir=self.d, id=i, text=text, replace=False, override="")
        with contextlib.redirect_stdout(io.StringIO()):
            cli_orch.cmd_report(a)
        return i

    def gates(self):
        """The real task gates of the job worktree, reported to the log. -> the verdict."""
        verdict, text = taskgates.run(STAGE, TID, self.d)
        self.step("script", f"VERDICT: {verdict}\n{text}", TASK_GATES_WHY)
        return verdict

    def next(self):
        evs = self.events()
        self.a.orch_events = evs
        d = steps.next_step(self.a, TASK, steps_history.history(evs, TID), "a99")
        assert d is not None
        return d["action"], d.get("agent"), d.get("why") or ""

    def dev_and_green_tests(self):
        self.step("dev", "VERDICT: DONE\nGates: green\n")
        self.step("script", "VERDICT: DONE\n", TEST_RUN_WHY)

    def test_a_gate_the_stage_fixed_since_runs_again_and_is_green(self):
        self.dev_and_green_tests()
        self.commit(self.main, "fixed", "1")  # another task lands the fix after this job branched
        self.assertEqual(self.gates(), "FAIL")
        self.assertTrue((self.job / "fixed").is_file(), "the job branch was not rebased")
        self.assertTrue((self.job / "b.py").is_file())
        action, agent, why = self.next()
        self.assertEqual((action, agent), ("dispatch", "script"))
        self.assertTrue(why.startswith(TEST_RUN_WHY), why)  # the green test run was of the old base: it runs again too
        self.step("script", "VERDICT: DONE\n", TEST_RUN_WHY)
        self.assertTrue(self.next()[2].startswith(TASK_GATES_WHY))
        self.assertEqual(self.gates(), "DONE")
        self.assertNotEqual(self.next()[1], "dev")
        self.assertEqual([e["role"] for e in self.events() if e["ev"] == "dispatch"].count("dev"), 1)

    def test_every_check_a_newer_stage_can_turn_green_runs_again(self):
        for why in (TEST_RUN_WHY, JOB_CHECK_WHY, RELATED_TESTS_WHY):
            with self.subTest(why=why):
                self.step("dev", "VERDICT: DONE\nGates: green\n")
                self.commit(self.main, f"new{self.n}", "1")
                red = self.step("script", "VERDICT: FAIL\ntest_shape.py failed\n", why)
                self.assertNotIn(red, [e.get("id") for e in steps_history.history(self.events(), TID)])
                self.assertEqual(self.next()[:2], ("dispatch", "script"))

    def test_a_second_red_goes_to_the_dev_even_when_the_stage_moved_again(self):
        self.commit(self.job, "b.py", "bad = 1\n")
        self.dev_and_green_tests()
        self.commit(self.main, "fixed", "1")
        self.assertEqual(self.gates(), "FAIL")
        self.assertEqual(self.next()[1], "script")
        self.commit(self.main, "other2", "1")
        self.assertEqual(self.gates(), "FAIL")
        self.assertEqual(self.next()[:2], ("dispatch", "dev"))
        fails = steps._taskgate_fails(self.a, TASK, [])
        self.assertEqual([e["id"] for e in fails], [f"a{self.n}"])  # the red of the old base takes no dev round away

    def test_a_red_on_an_up_to_date_branch_goes_to_the_dev(self):
        self.commit(self.main, "fixed", "1")
        git(str(self.job), "rebase", "-q", "dev")
        self.commit(self.job, "b.py", "bad = 1\n")
        self.dev_and_green_tests()
        self.assertEqual(self.gates(), "FAIL")
        self.assertEqual(self.next()[:2], ("dispatch", "dev"))
        self.assertFalse([e for e in self.events() if e["ev"].startswith("retry")])

    def test_a_rebase_conflict_changes_nothing_and_the_red_goes_to_the_dev(self):
        self.commit(self.job, "a.py", "x = 2\n")
        self.dev_and_green_tests()
        self.commit(self.main, "a.py", "x = 3\n")
        self.commit(self.main, "fixed", "1")
        head = git(str(self.job), "rev-parse", "HEAD")
        self.assertEqual(self.gates(), "FAIL")
        self.assertEqual(git(str(self.job), "rev-parse", "HEAD"), head)
        self.assertEqual(git(str(self.job), "status", "--porcelain"), "")
        self.assertEqual(self.next()[:2], ("dispatch", "dev"))

    def test_the_note_of_the_leads_retry_stays_the_note_of_the_task(self):
        lead = {"ev": "retry", "task": TID, "note": "see b.py:1"}
        rerun = {"ev": "retry", "task": TID, "from": "script", "role": "script", "id": "a2", "note": "rebased"}
        self.assertEqual(retry_note.latest_note([lead, rerun], TID), "see b.py:1")


if __name__ == "__main__":
    unittest.main()
