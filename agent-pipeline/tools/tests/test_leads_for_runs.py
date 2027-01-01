"""leads_for really runs local.py (every other test sets PIPELINE_NO_LEADS): leads reach the brief, a failure is not cached."""

import glob
import os
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_phases, briefs, code_pack
from pipeline.configuration import ENV_NO_LEADS, PROJECT_DEFAULTS, SEARCH_TIMEOUT_S
from search import lpcall
from tests.support.tmpdirs import tracked_mkdtemp


def fake_local(stdout):
    """The answer of `lp find`, "" when it finds nothing or fails."""
    return mock.patch.object(code_pack, "lp", return_value=stdout)


class LeadsForRuns(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp(prefix="synthetic-project-")
        os.makedirs(os.path.join(self.d, ".work", "s"))
        with open(os.path.join(self.d, "a.py"), "w", encoding="utf-8") as f:
            f.write("def f():\n    return 1\n")
        self.a = SimpleNamespace(dir=self.d, stage="s")
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(ENV_NO_LEADS, None)  # these tests need the real path

    def test_two_leads_reach_the_brief(self):
        with fake_local("a.py:1\nb.py:2\n") as run:
            text = briefs.leads_for(self.a, "k1", "where is f")
        self.assertEqual(run.call_args[0][1:], ("find", "where is f", "--no-model", "--short"))
        self.assertEqual(run.call_args.kwargs, {"t": SEARCH_TIMEOUT_S})
        self.assertLessEqual(SEARCH_TIMEOUT_S, 60)  # the longest a driver stands still for a search
        self.assertIn("`lp find`", text)
        self.assertIn("a.py:1", text)
        self.assertIn("b.py:2", text)

    def test_a_search_that_raises_gives_nothing(self):
        with mock.patch.object(code_pack, "lp", side_effect=OSError("no python")), mock.patch.object(code_pack, "swallowed") as logged:
            self.assertEqual(briefs.leads_for(self.a, "k2", "where is f"), "")
        logged.assert_called_once()

    def test_a_search_over_the_time_limit_is_ended_and_gives_nothing(self):
        slow = os.path.join(self.d, "slow.py")
        with open(slow, "w", encoding="utf-8") as f:
            f.write("import time\nprint('a.py:1', flush=True)\ntime.sleep(60)\n")
        began = time.monotonic()
        with mock.patch.object(lpcall, "LOCAL", slow), mock.patch.object(code_pack, "SEARCH_TIMEOUT_S", 0.5):
            self.assertEqual(briefs.leads_for(self.a, "k5", "where is f"), "")
        self.assertLess(time.monotonic() - began, 20)

    def test_the_reason_names_the_limit_only_when_it_was_reached(self):
        with fake_local(""):
            self.assertEqual(
                code_pack.pack_or_reason(self.d, "where is f")[1],
                f"(`lp find` gave nothing for {os.path.basename(self.d)}: ask it yourself, one point at a time)",
            )
        with mock.patch.object(code_pack, "lp", side_effect=lambda *_a, **_k: time.sleep(0.02) or ""), mock.patch.object(code_pack, "SEARCH_TIMEOUT_S", 0.01):
            self.assertIn("was ended after 0.01 s without an answer", code_pack.pack_or_reason(self.d, "where is f")[1])
        with fake_local("a.py:1\n"):
            self.assertEqual(code_pack.pack_or_reason(self.d, "where is f"), ["", code_pack.PACK_HEAD, "a.py:1"])

    def test_a_failed_search_is_not_cached(self):
        with fake_local(""):
            self.assertEqual(briefs.leads_for(self.a, "k3", "where is f"), "")
        with fake_local("a.py:1\n"):  # the model is back: the next call searches again
            self.assertIn("`lp find`", briefs.leads_for(self.a, "k3", "where is f"))

    def test_changed_text_refreshes_the_cached_leads(self):
        with fake_local("old.py:1\n"):
            self.assertIn("old.py", briefs.leads_for(self.a, "k4", "where is f"))
        with fake_local("new.py:1\n"):
            self.assertIn("old.py", briefs.leads_for(self.a, "k4", "where is f"))  # same text: cached
            self.assertIn("new.py", briefs.leads_for(self.a, "k4", "where is g (task edited after a retry)"))

    def test_fix_rounds_have_their_own_lead_cache(self):
        tasks = [{"id": "task-1", "wave": 1}]
        flags = {"ui": False}
        cfg = dict(PROJECT_DEFAULTS, audit_file="AUDIT.md")
        audit_dir = self.d
        with fake_local("a.py:1\n"):
            next(audit_phases._fix_phases(self.a, cfg, audit_phases.AuditRun(flags, True, False), tasks, audit_dir, [("audit-code", "FIXES")], 1))
            next(audit_phases._fix_phases(self.a, cfg, audit_phases.AuditRun(flags, True, False), tasks, audit_dir, [("audit-code", "FIXES")], 2))
        found = glob.glob(os.path.join(self.d, ".work", "s", "leads", "leads-fix-plan*.md"))
        names = sorted(os.path.basename(p) for p in found)
        self.assertEqual(names, ["leads-fix-plan-1.md", "leads-fix-plan-2.md"])


if __name__ == "__main__":
    unittest.main()
