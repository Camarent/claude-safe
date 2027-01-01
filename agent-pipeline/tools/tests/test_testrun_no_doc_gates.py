"""testrun has no job-time doc gates: no cite check, no doc-cite check, no docs-impact check. A job whose diff changes a file that a doc cites is not failed by testrun."""

import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from tests.support.tmpdirs import tracked_mkdtemp

DOC_CITING_CHANGED_CODE = "docs/m.md"  # the doc names the changed code path; the job diff leaves the doc unchanged
CHANGED_CODE = "pipeline/code.py"
DIFF = f"diff --git a/{CHANGED_CODE} b/{CHANGED_CODE}\n--- a/{CHANGED_CODE}\n+++ b/{CHANGED_CODE}\n@@ -0,0 +1 @@\n+x = 1\n"


def box():
    d = tracked_mkdtemp()
    os.makedirs(f"{d}/.work/s")
    os.makedirs(f"{d}/pipeline")
    os.makedirs(f"{d}/docs")
    with open(f"{d}/pipeline.local.json", "w") as f:
        f.write('{"worktrees": false}')
    with open(f"{d}/{CHANGED_CODE}", "w") as f:
        f.write("x = 1\n")
    with open(f"{d}/{DOC_CITING_CHANGED_CODE}", "w") as f:
        f.write(f"see {CHANGED_CODE}\n")
    with open(f"{d}/.work/s/task-1.md", "w") as f:
        f.write("# t\nTest: true\n")
    return d


def green(argv, **_kw):
    return subprocess.CompletedProcess(argv, 0, "", "")


def scan_clean(*_a):
    return []


class TestRunNoDocGates(unittest.TestCase):
    def test_no_doc_gate_names_in_testrun(self):
        for name in ("_cite_findings", "_docs_impact_findings", "cite_check", "doc_cites_job", "docs_impact", "plan_docs_impact"):
            self.assertFalse(hasattr(testrun, name), name)

    def test_job_changing_a_cited_file_is_not_failed(self):
        d = box()
        verdict, note = testrun.run("s", "task-1", d, runner=green, scan=scan_clean, diff_fn=lambda *_a: DIFF)
        self.assertEqual(verdict, testrun.DONE)
        self.assertNotIn("docs impact", note)
        self.assertNotIn("cite", note)
