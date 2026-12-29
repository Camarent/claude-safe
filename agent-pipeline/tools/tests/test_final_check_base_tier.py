"""final_check base-tier comparison: a final-check tier (`gates_merge`/`gates_final`, the tiers the stage gates skip) that is red on the base commit too is reported `red on base` and still blocks; green on the base and red now blocks. Skipping the base comparison fails the first test (mutation)."""

import io
import json
import os
import subprocess
import sys
import unittest
import unittest.mock
from contextlib import redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import final_check as fc
from audit import taskgates
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

CHECK, TIER = "stub-check", "stub-tier"
TIER2 = "stub-tier2"
STAGE = "s"


class RunFinalBaseTierTest(unittest.TestCase):
    def setUp(self):
        self.stage = tracked_mkdtemp()
        self.base = tracked_mkdtemp()
        self.cfg = {"gates": [{"name": "check", "cmd": CHECK}], "gates_final": [{"name": "tier", "cmd": TIER}]}

    def runner(self, stage_rcs, base_rcs):
        def run(args, **kw):
            cmd = args[-1]
            rcs = stage_rcs if kw["cwd"] == self.stage else base_rcs
            rc = rcs.get(cmd, 0)
            return subprocess.CompletedProcess(args, rc, "", "boom\n" if rc else "ok\n")

        return run

    def names(self):
        return fc.gate_names(self.cfg, merge=True, final=True)

    def test_tier_red_on_base_and_now_is_red_and_blocks(self):
        res, base_red = fc.run_final(self.cfg, self.stage, dict(os.environ), base=self.base, runner=self.runner({CHECK: 0, TIER: 1}, {TIER: 1}))
        self.assertEqual(base_red, [TIER])
        self.assertEqual([r[1] for r in res], [0, 1])  # still red: the failure is not cleared
        rep = fc.report(res, self.names())
        self.assertTrue(rep.startswith("VERDICT: FAIL"), rep)  # a gate red on base and head blocks
        lines = fc.base_red_lines(base_red, self.names(), self.base)
        self.assertEqual(len(lines), 1)
        self.assertIn("gate tier: red on base", lines[0])
        self.assertIn(TIER, lines[0])
        self.assertIn("fix it in this batch", lines[0])

    def test_tier_green_on_base_and_red_now_blocks(self):
        res, cleared = fc.run_final(self.cfg, self.stage, dict(os.environ), base=self.base, runner=self.runner({CHECK: 0, TIER: 1}, {TIER: 0}))
        self.assertEqual(cleared, [])
        self.assertEqual([r[1] for r in res], [0, 1])
        rep = fc.report(res, self.names())
        self.assertTrue(rep.startswith("VERDICT: FAIL"), rep)
        self.assertIn("gate tier: FAILED", rep)
        self.assertEqual(fc.base_red_lines(cleared, self.names(), self.base), [])


class MainBaseHeadTest(unittest.TestCase):
    """--base-head: the final check compares a red gate with a worktree at the base commit."""

    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        git(self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        git(self.m, "add", "f")
        git(self.m, "commit", "-qm", "i")
        self.base_head = git(self.m, "rev-parse", "HEAD")

    def write_cfg(self, cmd):
        with open(f"{self.t}/pipeline.json", "w", encoding="utf-8") as f:
            json.dump({"repo": "main", "gates_final": [{"name": "tier", "cmd": cmd}]}, f)

    def run_main(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(fc.main(["--dir", self.t, "--stage", "s", "--base-head", self.base_head]), 0)
        return out.getvalue()

    def test_red_on_base_and_now_is_red_on_base_and_blocks(self):
        self.write_cfg("exit 3")  # red on the stage head and on the base commit
        text = self.run_main()
        self.assertIn("VERDICT: FAIL", text)
        self.assertIn("gate tier: red on base", text)
        with open(f"{self.t}/.work/s/metrics.jsonl", encoding="utf-8") as f:
            recs = [json.loads(x) for x in f if json.loads(x)["ev"] == "gate_cmd"]
        self.assertEqual([(r["gate"], r["rc"], r["base_red"]) for r in recs], [("tier", 3, True)])

    def test_green_on_base_and_red_now_blocks(self):
        with open(f"{self.m}/f2", "w") as f:  # the stage head adds f2; the base commit has not
            f.write("y")
        git(self.m, "add", "f2")
        git(self.m, "commit", "-qm", "add f2")
        self.write_cfg("test ! -f f2")
        text = self.run_main()
        self.assertIn("VERDICT: FAIL", text)
        self.assertIn("gate tier: FAILED", text)
        self.assertNotIn("red on base", text)


class BaseTierStampTest(unittest.TestCase):
    """taskgates.base_tier_lines: a base command that times out or cannot run (WARN_BAD_RC) is not checked, so the stamp is not written and the next gate run compares again. The stamp is written once every command finished, in the same format as before."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.root = tracked_mkdtemp()
        os.makedirs(os.path.join(self.d, ".work", STAGE))
        self.stamp = os.path.join(self.d, ".work", STAGE, taskgates.BASE_TIERS_STAMP)
        self.cfg = {"gates_final": [{"name": "tier", "cmd": TIER}, {"name": "tier2", "cmd": TIER2}]}
        self.calls = []

    def runner(self, rcs):
        def run(args, **kw):
            self.calls.append(args[-1])
            rc = rcs.get(args[-1], 0)
            return subprocess.CompletedProcess(args, rc, "", "")

        return run

    def lines(self, rcs):
        return taskgates.base_tier_lines(self.cfg, self.d, STAGE, self.root, [], {}, runner=self.runner(rcs))

    def test_timed_out_base_tier_is_not_stamped_and_is_named_not_checked(self):
        lines = self.lines({TIER: 124, TIER2: 0})
        self.assertFalse(os.path.exists(self.stamp))  # no stamp: the next gate run compares again
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("gate tier: not checked on the stage base", lines[0])
        self.assertIn("not green", lines[0])
        self.assertNotIn("red on the stage base", lines[0])
        self.lines({TIER: 124, TIER2: 0})
        self.assertEqual(self.calls.count(TIER), 2)  # compared again on the second call

    def test_cannot_run_base_tier_is_not_stamped(self):
        lines = self.lines({TIER2: 127})
        self.assertFalse(os.path.exists(self.stamp))
        self.assertEqual([x.split(": ")[-1] for x in lines], [TIER2])
        self.assertIn("not checked on the stage base", lines[0])

    def test_all_finished_writes_stamp_once_in_same_format(self):
        lines = self.lines({TIER: 1, TIER2: 0})
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("red on the stage base too", lines[0])
        with open(self.stamp, encoding="utf-8") as f:
            self.assertEqual(f.read(), json.dumps([TIER]) + "\n")
        self.assertEqual(self.lines({TIER: 1, TIER2: 0}), [lines[0]])  # read from the stamp
        self.assertEqual(self.calls.count(TIER), 1)  # no second base run


if __name__ == "__main__":
    unittest.main()
