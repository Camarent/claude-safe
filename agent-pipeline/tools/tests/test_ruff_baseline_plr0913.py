"""ruff_baseline PLR0913 at max-args 8: a 9-parameter function is a hit, an 8-parameter one is not; the real baseline lines are well formed.

Each seed is a function in a temp tree; the ruff run that finds its hits passes the RUFF_RULE_CONFIG options."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ruff_baseline
from pipeline.configuration import RUFF_BASELINE_DIR, RUFF_BASELINE_EXT

RULE = "PLR0913"
SCAN = "tools"
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def seed(params):
    """-> the source of one function taking PARAMS positional parameters named p1..pN."""
    names = ", ".join(f"p{i}" for i in range(1, params + 1))
    return f"def check({names}):\n    return p1\n"


class RuffBaselinePlr0913Test(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = os.path.realpath(t.name)
        os.makedirs(os.path.join(self.d, SCAN))
        self.src = os.path.join(self.d, SCAN, "mod.py")

    def put(self, text):
        with open(self.src, "w", encoding="utf-8") as fh:
            fh.write(text)

    def hits(self):
        return ruff_baseline._hits(self.d, SCAN, [RULE])

    def test_nine_parameters_is_a_hit(self):
        self.put(seed(9))
        self.assertEqual(self.hits(), [(RULE, "tools/mod.py", "check")])

    def test_eight_parameters_is_not_a_hit(self):
        self.put(seed(8))
        self.assertEqual(self.hits(), [])

    def test_baseline_lines_are_well_formed(self):
        path = os.path.join(REPO, RUFF_BASELINE_DIR, RULE + RUFF_BASELINE_EXT)
        rows = []  # a missing file is an empty baseline
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                rows = [line.rstrip("\n") for line in fh if line.strip() and not line.startswith("#")]
        for row in rows:  # no rows is valid: every accepted hit is fixed
            fields = row.split("\t")
            self.assertEqual(len(fields), 4, row)
            self.assertEqual(fields[0], RULE, row)
            self.assertTrue(fields[1].endswith(".py"), row)
            self.assertTrue(fields[2], row)
            self.assertTrue(fields[3].isdigit(), row)


if __name__ == "__main__":
    unittest.main()
