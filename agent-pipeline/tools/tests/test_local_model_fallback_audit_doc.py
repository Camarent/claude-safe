"""docs/local-model-fallback-audit.md: every row names an existing file under agent-pipeline/tools and a symbol defined there; the Gaps section exists."""

import os
import re
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = os.path.join(os.path.dirname(os.path.dirname(TOOLS)), "docs", "local-model-fallback-audit.md")
ROW_RE = re.compile(r"^\|\s*(\S+)\s+(\S+)\s*\|\s*falls back to Haiku: (yes|no)\s*\|\s*metered: (yes|no)\s*\|$")


def _rows(text):
    return [m.groups() for m in (ROW_RE.match(ln) for ln in text.splitlines()) if m]


class LocalModelFallbackAuditDocTest(unittest.TestCase):
    def setUp(self):
        with open(DOC, encoding="utf-8") as fh:
            self.text = fh.read()

    def test_rows_name_existing_files_and_symbols(self):
        rows = _rows(self.text)
        self.assertGreater(len(rows), 0)
        for path, sym, *_ in rows:
            full = os.path.join(TOOLS, path)
            self.assertTrue(os.path.isfile(full), f"missing file: {path}")
            with open(full, encoding="utf-8") as fh:
                src = fh.read()
            self.assertRegex(src, r"\b" + re.escape(sym) + r"\b", f"{path} has no symbol {sym}")

    def test_gaps_section_exists(self):
        self.assertRegex(self.text, r"(?m)^## Gaps$")


if __name__ == "__main__":
    unittest.main()
