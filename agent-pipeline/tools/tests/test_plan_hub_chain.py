"""Hub-chain warning (plan_hub_chain): a depends chain linked only by one shared file (synthetic data only)."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check
from pipeline.configuration import WORK_DIR
from pipeline.plan_hub_chain import HUB_CHAIN_PREFIX, hub_chain_warnings

HUB = "pkg/__init__.py"


class HubChainWarningsTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="synthetic-hub-chain-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.d = os.path.join(self.root, WORK_DIR, "s")
        os.makedirs(self.d)

    def task(self, n, paths, depends=()):
        with open(os.path.join(self.d, f"task-{n}.md"), "w", encoding="utf-8") as f:
            f.write(f"# T{n}\nPredicted paths: {paths}\n")
        return {"id": f"task-{n}", "wave": n, "depends": [f"task-{x}" for x in depends]}

    def test_five_delete_tasks_chained_by_hub_file_warn_once(self):
        ents = [
            self.task(1, f"pkg/alpha.py, tests/test_alpha.py, {HUB}"),
            self.task(2, f"pkg/beta.py, tests/test_beta.py, {HUB}", depends=[1]),
            self.task(3, f"pkg/gamma.py, tests/test_gamma.py, {HUB}", depends=[2]),
            self.task(4, f"pkg/delta.py, tests/test_delta.py, {HUB}", depends=[3]),
            self.task(5, f"pkg/epsilon.py, tests/test_epsilon.py, {HUB}", depends=[4]),
        ]
        got = hub_chain_warnings(self.d, ents)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith(HUB_CHAIN_PREFIX))
        for n in range(1, 6):
            self.assertIn(f"task-{n}", got[0])
        self.assertIn(HUB, got[0])
        self.assertEqual(plan_check.errors_of(got), [], "a hub-chain: line never fails a check")

    def test_two_task_chain_not_flagged(self):
        ents = [
            self.task(1, f"pkg/alpha.py, {HUB}"),
            self.task(2, f"pkg/beta.py, {HUB}", depends=[1]),
        ]
        self.assertEqual(hub_chain_warnings(self.d, ents), [])

    def test_pairs_sharing_two_paths_not_flagged(self):
        ents = [
            self.task(1, f"pkg/a.py, pkg/x.py, {HUB}"),
            self.task(2, f"pkg/b.py, pkg/x.py, {HUB}", depends=[1]),
            self.task(3, f"pkg/c.py, pkg/x.py, {HUB}", depends=[2]),
        ]
        self.assertEqual(hub_chain_warnings(self.d, ents), [])
