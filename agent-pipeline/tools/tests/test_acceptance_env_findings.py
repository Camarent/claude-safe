"""The acceptance-vs-gate environment findings file exists and names each missing input."""

import unittest
from pathlib import Path

FINDINGS = Path(__file__).resolve().parents[3] / "docs" / "research" / "accept-env.md"

# each missing or different input the findings name, by the symbol or key it is read from
NAMED_INPUTS = [
    "qrun._test_env",
    "test_env",
    "acceptance._add_worktree",
    "ACCEPTANCE_TMP_PREFIX",
    "worktree_setup._run_setup",
    "acceptance_prep",
    "acceptance.qrun_runner",
    "QRUN_PG_FLAG",
    "qrun_pg_var",
    "qrun_pg_start",
    "util.strip_qrun_prefix",
    "QRUN_PREFIX",
]


class AcceptanceEnvFindingsTest(unittest.TestCase):
    def test_findings_file_exists(self):
        self.assertTrue(FINDINGS.is_file(), f"missing findings file: {FINDINGS}")

    def test_findings_name_each_input(self):
        text = FINDINGS.read_text(encoding="utf-8")
        missing = [name for name in NAMED_INPUTS if name not in text]
        self.assertEqual(missing, [], "findings do not name these inputs")


if __name__ == "__main__":
    unittest.main()
