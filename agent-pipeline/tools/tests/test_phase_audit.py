"""Synthetic tests: which phases get audited."""

import os
import subprocess
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_format, audit_phases, cli_plan, remit_split
from pipeline.configuration import CLEAN, FIXES, REAUDIT_OLDER_HEADING, project
from pipeline.phase_audit import audit_due
from tests.support.tmpdirs import tracked_mkdtemp


class AuditDue(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        cli_plan.main(["plan-init", "--feature", "F", "--goal", "g", "--dir", self.d])
        prev = None
        for n in "abcd":
            cli_plan.main(
                [
                    "phase",
                    "--feature",
                    "F",
                    "--name",
                    n,
                    "--goal",
                    n,
                    "--done-when",
                    "true",
                    "--paths",
                    f"src/{n}",
                    *(["--depends", prev] if prev else []),
                    "--dir",
                    self.d,
                ]
            )
            prev = n

    def folder(self, i):
        return os.path.join(self.d, ".work", "F", "phases", ["01-a", "02-b", "03-c", "04-d"][i])

    def tasks(self, i, n):
        os.makedirs(self.folder(i), exist_ok=True)
        with open(os.path.join(self.folder(i), "TASKS.md"), "w") as f:
            f.write(
                "| task | what | owner | price | review |\n|---|---|---|---|---|\n"
                + "".join(f"| task-{k} | x | dev | 1 | task |\n" for k in range(1, n + 1))
                + "\n## Graph\nGraph: depends\n"
            )

    def test_size_decides_for_middle_phases_and_last_is_always_audited(self):
        self.tasks(0, 40)
        self.assertTrue(audit_due(self.folder(0), 40, 25, self.d))  # a big middle phase is audited
        self.tasks(0, 5)
        self.assertFalse(audit_due(self.folder(0), 5, 25, self.d))  # a small one is not
        self.tasks(1, 10)
        self.assertFalse(audit_due(self.folder(1), 10, 25, self.d))  # 5 + 10 pending
        self.tasks(2, 12)
        self.assertTrue(audit_due(self.folder(2), 12, 25, self.d))  # 5 + 10 + 12 reaches the threshold
        self.assertTrue(audit_due(self.folder(3), 1, 25, self.d))  # the last phase: always

    def test_last_task_phase_before_finish_is_not_audited_but_finish_is(self):
        cli_plan.main(["phase", "--feature", "F", "--name", "finish", "--goal", "f", "--done-when", "true", "--paths", "x", "--depends", "d", "--dir", self.d])
        self.tasks(3, 40)
        self.assertFalse(audit_due(self.folder(3), 40, 25, self.d))  # 04-d is the last task phase: finish audits it
        fin = os.path.join(self.d, ".work", "F", "phases", "05-finish")
        self.assertTrue(audit_due(fin, 1, 25, self.d))

    def test_an_audited_phase_resets_the_count_and_plain_stages_are_always_audited(self):
        self.tasks(0, 20)
        self.tasks(1, 10)
        os.makedirs(os.path.join(self.folder(0), "audits"))
        open(os.path.join(self.folder(0), "audits", "audit-sec.md"), "w").close()
        self.assertFalse(audit_due(self.folder(1), 10, 25, self.d))  # 20 were audited: only 10 pending
        plain = os.path.join(self.d, ".work", "plain")
        os.makedirs(plain)
        self.assertTrue(audit_due(plain, 1, 25, self.d))


class ReauditOlderSection(unittest.TestCase):
    """Re-audit: findings in files the fix commits touched block; findings under the older-files heading never block."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        os.makedirs(os.path.join(self.d, ".work", "F", "audits"))
        with open(os.path.join(self.d, ".work", "F", "audits", "sec-auditor.md"), "w") as f:
            f.write("VERDICT: FIXES\n")
        self.a = SimpleNamespace(dir=self.d, stage="F", feature=None)
        self.enterContext(patch.object(audit_format, "stage_work_branch", return_value="job/F"))
        self.enterContext(patch.object(remit_split, "project", return_value={}))

    def git(self, fake):
        self.enterContext(patch.object(audit_phases.gitx, "try_text", side_effect=fake))

    def test_clause_lists_touched_files_and_the_older_heading(self):
        def fake(repo, *args):
            return "abc123\n" if args[0] == "rev-list" else "src/a.py\nsrc/b.py\n"

        self.git(fake)
        clause = audit_format._reaudit_clause(self.a, {}, "sec-auditor", "-2")
        self.assertIn("The fix commits touched: src/a.py, src/b.py.", clause)
        self.assertIn(REAUDIT_OLDER_HEADING, clause)

    def test_older_split_keeps_older_findings_out_of_the_blocking_set(self):
        report = f"- should-fix: src/a.py wrong\n{REAUDIT_OLDER_HEADING}\n- should-fix: old module wrong\n## Next\n- FAIL: after\n"
        severe, older = remit_split.older_split(report)
        self.assertEqual(severe, ["- should-fix: src/a.py wrong", "- FAIL: after"])
        self.assertEqual(older, ["- should-fix: old module wrong"])

    def test_older_only_findings_yield_no_fixes(self):
        self.git(lambda *a: "abc123\n" if a[0] == "rev-list" else "src/a.py\n")
        d = {"role": "sec-auditor", "task": "audit-sec"}
        older = f"VERDICT: FIXES\n{REAUDIT_OLDER_HEADING}\n- should-fix: old module wrong\n"
        self.assertEqual(remit_split.remit_verdict(self.a, d, FIXES, older), (CLEAN, ["- should-fix: old module wrong"]))

    def test_touched_file_finding_still_yields_fixes(self):
        self.git(lambda *a: "abc123\n" if a[0] == "rev-list" else "src/a.py\n")
        d = {"role": "sec-auditor", "task": "audit-sec"}
        touched = f"VERDICT: FIXES\n- should-fix: src/a.py wrong\n{REAUDIT_OLDER_HEADING}\n- should-fix: old module wrong\n"
        self.assertEqual(remit_split.remit_verdict(self.a, d, FIXES, touched)[0], FIXES)


AUDITED_EPOCH = 1577836800  # 2020-01-01 00:00 UTC: the audited commit
FIX_EPOCH = AUDITED_EPOCH + 86400  # the fix commit, one day later
REPORT_EPOCH = AUDITED_EPOCH + 3600  # the report mtime, between the two commits


def _git(d, *args, date=None):
    env = dict(os.environ, GIT_AUTHOR_DATE=f"@{date} +0000", GIT_COMMITTER_DATE=f"@{date} +0000") if date else None
    return subprocess.run(
        ["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True, text=True, env=env
    ).stdout.strip()


class ReauditBaseFromHeader(unittest.TestCase):
    """Re-audit base: the audited sha on report line 1 is the diff base; the report mtime is only the fallback."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        _git(self.d, "init", "-q")
        with open(os.path.join(self.d, "a.txt"), "w") as f:
            f.write("a\n")
        _git(self.d, "add", "a.txt")
        _git(self.d, "commit", "-qm", "audited", date=AUDITED_EPOCH)
        self.audited = _git(self.d, "rev-parse", "--short", "HEAD")
        os.makedirs(os.path.join(self.d, ".work", "F", "audits"))
        self.rep = os.path.join(self.d, ".work", "F", "audits", "sec-auditor.md")
        self.write_report(f"# sec-auditor, HEAD ({self.audited})\nVERDICT: FIXES\n")
        with open(os.path.join(self.d, "fix.py"), "w") as f:
            f.write("x = 1\n")
        _git(self.d, "add", "fix.py")
        _git(self.d, "commit", "-qm", "fix", date=FIX_EPOCH)
        # the report is touched after the fix commit: mtime alone would pick the fix commit as the base
        later = time.time() + 3600
        os.utime(self.rep, (later, later))
        self.a = SimpleNamespace(dir=self.d, stage="F", feature=None)
        self.enterContext(patch.object(audit_format, "stage_work_branch", return_value="HEAD"))

    def write_report(self, text):
        with open(self.rep, "w") as f:
            f.write(text)

    def test_fix_commit_file_is_listed_from_the_header_sha(self):
        self.assertEqual(audit_format.fix_touched_files(self.a, {}, "sec-auditor", "-2"), ["fix.py"])

    def test_sha_on_a_later_line_is_ignored(self):
        self.write_report(f"VERDICT: FIXES\nsummary\n# sec-auditor, HEAD ({self.audited})\n")
        self.assertEqual(audit_format.fix_touched_files(self.a, {}, "sec-auditor", "-2"), [])

    def test_the_verdict_line_the_report_command_writes_may_stand_above_the_header(self):
        self.write_report(f"VERDICT: FIXES\n# sec-auditor, HEAD ({self.audited})\n")
        self.assertEqual(audit_format.fix_touched_files(self.a, {}, "sec-auditor", "-2"), ["fix.py"])

    def test_unknown_header_sha_falls_back_to_mtime(self):
        self.write_report("# sec-auditor, HEAD (0123456)\nVERDICT: FIXES\n")
        # mtime between the audited and fix commits: the fallback must pick the audited commit as base
        os.utime(self.rep, (REPORT_EPOCH, REPORT_EPOCH))
        self.assertEqual(audit_format.fix_touched_files(self.a, {}, "sec-auditor", "-2"), ["fix.py"])

    def test_hung_cat_file_falls_back_to_mtime_without_raising(self):
        real_run = audit_phases.gitx.run

        def fake(repo, *args, **kw):
            if args[:1] == ("cat-file",):
                raise subprocess.TimeoutExpired(list(args), 1)
            return real_run(repo, *args, **kw)

        self.enterContext(patch.object(audit_phases.gitx, "run", side_effect=fake))
        os.utime(self.rep, (REPORT_EPOCH, REPORT_EPOCH))
        # a git call that times out must not escape: the mtime fallback still lists the fix commit's file
        self.assertEqual(audit_format.fix_touched_files(self.a, {}, "sec-auditor", "-2"), ["fix.py"])

    def test_audit_prompt_asks_for_the_header_line(self):
        prompt = audit_format.audit_prompt(
            self.a, project(self.d), {"effort": None, "why": "", "ui": False}, False, audit_format.PromptSpec("sec-auditor", "sec-auditor", "", "low")
        )
        self.assertIn("The text of your report starts with the line `# sec-auditor, HEAD (<short sha of the audited HEAD>)`", prompt)


class AuditStepFindingsWiring(unittest.TestCase):
    """_audit_step passes the newest findings file of the audit run to audit_prompt (the findings= wiring)."""

    def setUp(self):
        self.d = tracked_mkdtemp(prefix="synthetic-project-")
        self.a = SimpleNamespace(dir=self.d, stage="f", branch=None)
        raw = os.path.join(self.d, ".audits", "raw")
        os.makedirs(raw)
        for name, when in (("20260101-old-findings.json", 1_000_000), ("20260102-new-findings.json", 2_000_000)):
            path = os.path.join(raw, name)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("[]\n")
            os.utime(path, (when, when))

    def test_step_prompt_gets_the_newest_findings_file(self):
        findings = os.path.join(".audits", "raw", "20260102-new-findings.json")
        flags = {"effort": None, "why": "", "ui": False}
        with patch.object(audit_phases, "audit_prompt", wraps=audit_phases.audit_prompt) as prompt:
            audit_phases._audit_step(
                self.a, project(self.d), audit_phases.AuditRun(flags, False, False), audit_phases.AuditStep("audit-sec", "sec-auditor", {CLEAN})
            )
        self.assertEqual(prompt.call_args.args[4].findings, findings)


if __name__ == "__main__":
    unittest.main()
