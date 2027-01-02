"""The audit rounds after the first one, through the real driver steps on a stub stage in a real repo: who checks the fixes, on which model, by which diff, and
when the findings are filed instead. How many auditors the first round has changes none of it."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.configuration import MODEL_HAIKU, MODEL_SONNET
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FixRoundDrive, audit_report
from tests.support.gitrepo import git

NO_SHA = "abcdef1"  # of the stub reports; the reports of this stage name the head they judged
AUDITORS = ("arch-auditor", "sec-auditor")
LOST, RISKY, NIT = ("A1", "wrong", "the total is lost"), ("A1", "risky", "the helper is long"), ("", "nit", "a name is odd")
SECURITY = {"findings": [{"id": "A1", "severity": "risky", "file": "a.py", "line": 3, "text": "the key is logged", "area": "security"}]}


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class RoundStage(FixRoundDrive):
    """One planned task that touches security. Each fix plan adds one task, whose commit changes a file of its own."""

    COMBINED = False

    def setUp(self):
        super().setUp()
        git(self.d, "init", "-q", "-b", "master")
        Path(self.d, ".git/info/exclude").write_text(".work/\npipeline.local.json\n", encoding="utf-8")
        self.commit("base.txt", "base\n")
        git(self.d, "checkout", "-q", "-b", "dev")
        self.commit("store.py", "where = os.path.join(a, b)\ntext = read(path)\nsubprocess.run(cmd, shell=True)\n")
        self.setting(small_batch_audit_max_tasks=4 if self.COMBINED else 0)
        self.ran: dict[str, dict] = {}  # {audit step: its dispatch}, in order

    def commit(self, name, text):
        Path(self.d, name).write_text(text, encoding="utf-8")
        git(self.d, "add", name)
        git(self.d, "commit", "-qm", f"change {name}")

    def add_task(self, tid, title, head):
        super().add_task(tid, title, head)
        self.commit(f"{tid}.txt", "fixed\n")

    def answer(self, d, text):
        if d["agent"] in AUDITORS:
            step = self.step_of(d)
            self.assertNotIn(step, self.ran, "an audit ran again")
            self.ran[step] = d
        return super().answer(d, text.replace(NO_SHA, git(self.d, "rev-parse", "dev")))

    def rounds(self, *answered, **reports):
        """Drives the stage to its end. ANSWERED: for each fix plan the finding its task answers. REPORTS: {audit step, `_` for `-`: its report}.
        -> (the steps in order, the last message)."""
        self.plans = {f"fix-plan-{n}": [(f"task-{n + 1}", "fix", f"Answers: {which}")] for n, which in enumerate(answered, 1)}
        return self.drive({step.replace("_", "-"): [text] for step, text in reports.items()})


class TwoAuditorsTest(RoundStage, unittest.TestCase):
    def test_only_the_audit_that_asked_checks_the_fixes_and_their_diff(self):
        self.rounds("audit-arch/A1", audit_arch=audit_report("FIXES", LOST))
        self.assertEqual(sorted(self.ran), ["audit-arch", "audit-arch-2", "audit-sec"])
        brief = self.ran["audit-arch-2"]["prompt"]
        self.assertIn("review only the findings in .work/s/audits/audit-arch.md and the diff of the fix commits", brief)
        self.assertIn(" The fix commits touched: task-2.txt. ", brief)
        self.assertEqual((self.ran["audit-arch"]["model"], self.ran["audit-arch-2"]["model"]), (MODEL_SONNET, MODEL_HAIKU))
        self.assertEqual(self.ran["audit-arch-2"]["effort"], "low")

    def test_both_check_the_fixes_when_both_asked(self):
        self.rounds("audit-arch/A1, audit-sec/A1", audit_arch=audit_report("FIXES", LOST), audit_sec=audit_report("FIXES", LOST))
        self.assertEqual(sorted(self.ran), ["audit-arch", "audit-arch-2", "audit-sec", "audit-sec-2"])

    def test_a_second_round_for_a_wrong_finding_reads_the_second_fixes_only(self):
        wrong = audit_report("FIXES", LOST)
        order, _ = self.rounds("audit-arch/A1", "audit-arch-2/A1", audit_arch=wrong, audit_arch_2=wrong)
        self.assertEqual(sorted(self.ran), ["audit-arch", "audit-arch-2", "audit-arch-3", "audit-sec"])
        self.assertIn(" The fix commits touched: task-3.txt. ", self.ran["audit-arch-3"]["prompt"])
        self.assertIn("fix-plan-2", order)

    def test_a_third_look_that_still_finds_it_goes_to_the_lead(self):
        wrong = audit_report("FIXES", LOST)
        order, message = self.rounds("audit-arch/A1", "audit-arch-2/A1", audit_arch=wrong, audit_arch_2=wrong, audit_arch_3=wrong)
        self.assertEqual((order[-2:], "audit-arch-3" in message), (["audit-arch-3", "ask_main"], True))

    def test_a_second_look_with_a_smaller_finding_files_it(self):
        order, _ = self.rounds("audit-arch/A1", audit_arch=audit_report("FIXES", LOST), audit_arch_2=audit_report("FIXES", RISKY))
        self.assertIn("file-findings-2", order)
        self.assertNotIn("fix-plan-2", order)

    def test_a_second_look_with_a_security_finding_opens_the_second_round(self):
        order, _ = self.rounds("audit-sec/A1", "audit-sec-2/A1", audit_sec=audit_report("FIXES", LOST), audit_sec_2=audit_report("FIXES", RISKY))
        self.assertEqual(sorted(self.ran), ["audit-arch", "audit-sec", "audit-sec-2", "audit-sec-3"])
        self.assertIn("fix-plan-2", order)

    def test_a_nit_gets_no_task_and_no_second_look(self):
        order, _ = self.rounds(audit_arch=audit_report("FIXES", NIT))
        self.assertEqual(([s for s in order if s.startswith("fix-plan")], sorted(self.ran)), ([], ["audit-arch", "audit-sec"]))


class CombinedTest(RoundStage, unittest.TestCase):
    """A small stage: its one auditor checks the fixes in every round, never on the cheap model."""

    COMBINED = True

    def test_every_round_runs(self):
        wrong = audit_report("FIXES", LOST)
        self.rounds("audit-arch/A1", "audit-arch-2/A1", audit_arch=wrong, audit_arch_2=wrong)
        self.assertEqual(list(self.ran), ["audit-arch", "audit-arch-2", "audit-arch-3"])
        self.assertEqual({d["model"] for d in self.ran.values()}, {MODEL_SONNET})
        self.assertIn(" The fix commits touched: task-2.txt. ", self.ran["audit-arch-2"]["prompt"])

    def test_a_security_finding_opens_the_second_round(self):
        order, _ = self.rounds("audit-arch/A1", "audit-arch-2/A1", audit_arch=audit_report("FIXES", LOST), audit_arch_2=audit_report("FIXES", **SECURITY))
        self.assertIn("fix-plan-2", order)


if __name__ == "__main__":
    unittest.main()
