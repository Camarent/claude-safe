"""The retired coverage trials stay gone: `scripts/dev.sh` has no `covx` or `covserial` case or usage word, the docs that list the subcommands do not name them, and `cov` stays. The release history is not checked."""

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEV_SH = REPO_ROOT / "scripts" / "dev.sh"
SCRIPTS_DOC = REPO_ROOT / "docs" / "modules" / "scripts.md"
RETIRED_WORD = re.compile(r"\b(covx|covserial)\b")
CASE_LINE = re.compile(r"^\s*(\w+)\)\s")


class RetiredCoverageTrialsTest(unittest.TestCase):
    def test_dev_sh_has_no_retired_case_lines(self):
        cases = {m.group(1) for m in map(CASE_LINE.match, DEV_SH.read_text().splitlines()) if m}
        self.assertNotIn("covx", cases)
        self.assertNotIn("covserial", cases)

    def test_dev_sh_keeps_the_cov_case(self):
        cases = {m.group(1) for m in map(CASE_LINE.match, DEV_SH.read_text().splitlines()) if m}
        self.assertIn("cov", cases)

    def test_dev_sh_usage_header_names_no_retired_word(self):
        header = [line for line in DEV_SH.read_text().splitlines() if line.startswith("#")]
        self.assertEqual([], [line for line in header if RETIRED_WORD.search(line)])

    def test_scripts_doc_names_no_retired_word(self):
        self.assertEqual([], [line for line in SCRIPTS_DOC.read_text().splitlines() if RETIRED_WORD.search(line)])


if __name__ == "__main__":
    unittest.main()
