"""final_check base-tier comparison: a final-check tier (`gates_merge`/`gates_final`, the tiers the stage gates skip) that is red on the base commit too is reported `red on base` and does not block; green on the base and red now blocks. Skipping the base comparison fails the first test (mutation)."""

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
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

CHECK, TIER = "stub-check", "stub-tier"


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

    def test_tier_red_on_base_and_now_is_red_on_base_not_a_block(self):
        res, cleared = fc.run_final(self.cfg, self.stage, dict(os.environ), base=self.base, runner=self.runner({CHECK: 0, TIER: 1}, {TIER: 1}))
        self.assertEqual(cleared, [TIER])
        self.assertEqual([r[1] for r in res], [0, 0])  # cleared: not the stage's own fault
        rep = fc.report(res, self.names())
        self.assertTrue(rep.startswith("VERDICT: DONE"), rep)  # a base-red tier does not block
        lines = fc.base_red_lines(cleared, self.names(), self.base)
        self.assertEqual(len(lines), 1)
        self.assertIn("gate tier: red on base", lines[0])
        self.assertIn(TIER, lines[0])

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

    def test_red_on_base_and_now_is_red_on_base_and_does_not_block(self):
        self.write_cfg("exit 3")  # red on the stage head and on the base commit
        text = self.run_main()
        self.assertIn("VERDICT: DONE", text)
        self.assertIn("gate tier: red on base", text)
        with open(f"{self.t}/.work/s/metrics.jsonl", encoding="utf-8") as f:
            recs = [json.loads(x) for x in f if json.loads(x)["ev"] == "gate_cmd"]
        self.assertEqual([(r["gate"], r["rc"], r["base_red"]) for r in recs], [("tier", 0, True)])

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


if __name__ == "__main__":
    unittest.main()
