"""orch phases, group 1 of 4: see orch_harness.PhaseHarness (split from test_orch.py to keep each file fast)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from orch_harness import PhaseHarness, start_index_patch, stop_index_patch
from pipeline.configuration import FINAL_TEST_RERUN_STEP

# task ids the PhaseHarness writes into TASKS.md; asserts build from these names
TASK_ONE = "task-1"
TASK_TWO = "task-2"


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class DocsBriefTest(unittest.TestCase):
    def test_final_docs_brief_runs_public_words_gate(self):
        import tempfile
        from types import SimpleNamespace

        from pipeline import phases

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        a = SimpleNamespace(stage="s1", dir=tmp.name)
        st = phases._docs_step(a, {})
        self.assertIn("ops_steps.py public-words --dir", st["prompt"])
        self.assertIn("fix every file:line it prints", st["prompt"])


class FinalTestOrderTest(unittest.TestCase):
    """Driver order of the final tests: a green rerun on the stage head ends them; a rerun on an older head does not."""

    def setUp(self):
        from types import SimpleNamespace

        from pipeline import phases, phases_test
        from tests.support.gitrepo import git
        from tests.support.tmpdirs import tracked_mkdtemp

        self.phases = phases
        self.phases_test = phases_test
        self.git = git
        self.d = tracked_mkdtemp()
        git(self.d, "init", "-q")
        self.a = SimpleNamespace(stage="s", dir=self.d, feature=None)
        self.cfg = {"gates": [{"name": "g", "cmd": "true"}]}
        self.branch = phases.stage_work_branch(self.a, self.cfg)
        git(self.d, "commit", "-q", "--allow-empty", "-m", "one")
        git(self.d, "branch", "-f", self.branch)
        self.tasks = [{"id": "task-1", "wave": 1}]

    def head(self):
        return self.git(self.d, "rev-parse", self.branch)

    def ids(self, evs):
        return [s["id"] for g in self.phases_test.test_phases(self.a, self.cfg, {"ui": False}, self.tasks, evs) for s in g]

    def failed_run(self):
        return [
            {"ev": "dispatch", "task": "final-test", "head": "0" * 40},
            {"ev": "report", "task": "final-test", "verdict": "FAIL", "file": "/r/ft.md"},
        ]

    def rerun(self, head, verdict):
        step = FINAL_TEST_RERUN_STEP
        return [
            {"ev": "dispatch", "task": step, "head": head},
            {"ev": "report", "task": step, "verdict": verdict, "file": "/r/rr.md"},
        ]

    def test_green_rerun_on_current_head_skips_final_test_2(self):
        evs = [*self.failed_run(), *self.rerun(self.head(), "DONE")]
        self.assertNotIn("final-test-2", self.ids(evs))

    def test_green_rerun_on_older_head_still_schedules_final_test_2(self):
        triage = [{"ev": "report", "task": "final-test-triage", "verdict": "FAIL", "file": "/r/tr.md"}]
        evs = [*self.failed_run(), *self.rerun("1" * 40, "DONE"), *triage]
        self.assertIn("final-test-2", self.ids(evs))

    def test_green_rerun_on_current_head_ends_tests_before_the_merge_builders(self):
        from collections import defaultdict
        from types import SimpleNamespace

        flags = defaultdict(bool, test=True)  # every other flag off
        a = SimpleNamespace(stage="s", dir=self.d, feature=None)
        evs = [*self.failed_run(), *self.rerun(self.head(), "DONE")]
        steps = []
        for group in self.phases.final_phases(a, flags, self.tasks, evs):  # the generator is lazy: each new step reports DONE so the next one is reached
            for s in group:
                steps.append(s["id"])
                if not any(e.get("task") == s["id"] for e in evs):
                    evs.append({"ev": "report", "task": s["id"], "verdict": "DONE", "file": "/r/x.md"})
        self.assertNotIn("final-test-2", steps)
        self.assertEqual(steps[:2], ["final-test", FINAL_TEST_RERUN_STEP])
        self.assertIn("plan-vs-changes", steps)  # first audit step after the tests
        tests_after_audit = [s for s in steps[steps.index("plan-vs-changes") + 1 :] if s.startswith("final-test")]
        self.assertEqual(tests_after_audit, [])  # no test step after the audits and merge builders


class PhaseTest(PhaseHarness, unittest.TestCase):
    def test_tools_check_fail_asks_main_and_audits_wait(self):
        self.base()
        self.run_batch(["merger"], "DONE")
        self.run_batch(["tester", "web-tester"], "PASS", "PASS")
        self.run_batch(["docs-writer"], "DONE")
        self.run_batch(["script"], "DONE")  # plan-vs-changes: recall for every tested stage
        self.run_batch(["script"], "FAIL")
        r = self.go("next")
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("tools-check.md", r["message"])

    def test_tools_check_done_dispatches_audits(self):
        self.base()
        self.run_batch(["merger"], "DONE")
        self.run_batch(["tester", "web-tester"], "PASS", "PASS")
        self.run_batch(["docs-writer"], "DONE")
        self.run_batch(["script"], "DONE")  # plan-vs-changes: recall for every tested stage
        self.run_batch(["script"], "DONE")
        self.run_batch(["script"], "DONE")
        self.assertEqual(len(self.batch()), 3)  # tools-check, ux-shots; then sec + ux + arch in one pass

    def test_stage_without_audits_has_no_tools_check(self):
        with open(f"{self.d}/.work/s/TASKS.md", "a", encoding="utf-8") as f:
            f.write("flags: no-audit\n")
        self.base()
        self.run_batch(["merger"], "DONE")
        self.run_batch(["tester", "web-tester"], "PASS", "PASS")
        self.run_batch(["docs-writer"], "DONE")
        self.run_batch(["script"], "DONE")  # plan-vs-changes: recall for every tested stage
        self.tailpost()
        self.assertEqual(self.go("next")["action"], "done")

    def test_full_clean_run(self):
        self.base()
        m = self.run_batch(["merger"], "DONE")
        self.assertIn("batch b1", m[0]["prompt"])
        self.assertIn(f"{TASK_ONE} (dev report", m[0]["prompt"])
        self.run_batch(["tester", "web-tester"], "PASS", "PASS")
        self.run_batch(["docs-writer"], "DONE")
        self.run_batch(["script"], "DONE")  # plan-vs-changes: recall for every tested stage
        self.run_batch(["script"], "DONE")
        ds = self.run_batch(["arch-auditor", "sec-auditor", "ux-reviewer"], "CLEAN", "CLEAN", "CLEAN")  # one first pass; arch is first in sorted order
        self.assertEqual(
            {x["agent"]: x["model"] for x in ds}, {"arch-auditor": "sonnet", "sec-auditor": "sonnet", "ux-reviewer": "sonnet"}
        )  # sec and arch: Sonnet, Opus only with audit-high or after ESCALATE
        self.tailpost()
        self.assertEqual(self.go("next")["action"], "done")

    def test_audit_fixes_are_planned_by_sub_architect_and_run_as_normal_tasks(self):
        self.audited()
        self.plan_fix_tasks()
        d = self.run_batch(["dev"], "DONE")
        self.assertEqual(d[0]["model"], "haiku")  # plan text never picks Sonnet
        self.assertIn(f"{TASK_TWO}.md", d[0]["prompt"])  # model from the planner's row
        self.run_batch(["reviewer"], "PASS")
        m = self.run_batch(["merger"], "DONE")
        self.assertIn("batch b2", m[0]["prompt"])
        self.assertIn("nothing to merge = DONE", m[0]["prompt"])
        c = self.run_batch(["sec-auditor"], "CLEAN")
        self.assertIn("audit-sec-2.md", c[0]["prompt"])  # only the audit that asked for fixes runs again
        self.tailpost()
        self.assertEqual(self.go("next")["action"], "done")  # the re-audit was CLEAN

    def test_no_ux_block_no_ux_review(self):
        os.remove(f"{self.d}/AUDIT.md")
        self.base()
        self.run_batch(["merger"], "DONE")
        self.run_batch(["tester", "web-tester"], "PASS", "PASS")
        self.run_batch(["docs-writer"], "DONE")
        self.run_batch(["script"], "DONE")  # plan-vs-changes: recall for every tested stage
        self.run_batch(["script"], "DONE")
        self.run_batch(["script"], "SKIPPED")  # the ui stage has no ux block: the ux review is recorded as skipped, not run
        self.assertEqual(sorted(x["agent"] for x in self.batch()), ["arch-auditor", "sec-auditor"])

    def test_arch_audit_runs_in_the_first_pass_with_sec_and_ux(self):
        self.base()
        self.run_batch(["merger"], "DONE")
        self.run_batch(["tester", "web-tester"], "PASS", "PASS")
        self.run_batch(["docs-writer"], "DONE")
        self.run_batch(["script"], "DONE")  # plan-vs-changes: recall for every tested stage
        self.run_batch(["script"], "DONE")
        ds = self.run_batch(["arch-auditor", "sec-auditor", "ux-reviewer"], "CLEAN", "CLEAN", "CLEAN")
        self.assertEqual(sorted(x["agent"] for x in ds), ["arch-auditor", "sec-auditor", "ux-reviewer"])  # one first pass

    def test_audit_context_script_runs_before_the_audits_and_is_named_in_the_prompt(self):
        with open(f"{self.d}/AUDIT.md", "a", encoding="utf-8") as f:
            f.write('```audit-tools\nv | . | printf "" | vulture\n```\n')  # audit tools configured: audit-run and audit-context run as scripts
        self.base()
        self.run_batch(["merger"], "DONE")
        self.run_batch(["tester", "web-tester"], "PASS", "PASS")
        self.run_batch(["docs-writer"], "DONE")
        scripts, auditors = [], []
        for _ in range(8):
            b = self.batch()
            if b[0]["agent"] == "script":
                scripts.append(b[0]["prompt"])
                self.answer(b[0], "VERDICT: DONE")
            else:
                auditors = b
                break
        self.assertTrue(any("audit_context.py" in p and "--base master --head dev" in p and "--workspace" in p for p in scripts), scripts)
        self.assertTrue(
            any("plan_context.py stage" in p and "--base master --head dev" in p and f"--workspace {os.path.abspath(self.d)}" in p for p in scripts), scripts
        )
        for ag in ("sec-auditor", "arch-auditor"):
            pr = next((x["prompt"] for x in auditors if x["agent"] == ag), None)
            if pr is not None:
                self.assertIn("audit-context.md", pr)
                self.assertIn("plan-vs-changes.md", pr)
                self.assertIn("plan-context.md", pr)


if __name__ == "__main__":
    unittest.main()
