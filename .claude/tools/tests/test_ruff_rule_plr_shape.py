"""ruff PLR1714, PLR0912 and PLR0915 each report their seeded snippet and stay quiet on a clean one."""

import json
import os
import subprocess
import sys
import tempfile
import unittest


def _branchy_function(branches: int) -> str:
    body = "".join(f"    if x == {i}:\n        return {i}\n" for i in range(branches))
    return f"def f(x):\n{body}    return -1\n"


def _long_function(statements: int) -> str:
    body = "".join(f"    a{i} = {i}\n" for i in range(statements))
    return f"def f():\n{body}    return a0\n"


SNIPPETS = {
    "PLR1714": (
        "def f(x):\n    return x == 1 or x == 2\n",
        "def f(x):\n    return x in (1, 2)\n",
    ),
    "PLR0912": (_branchy_function(13), _branchy_function(3)),
    "PLR0915": (_long_function(51), _long_function(3)),
}


def ruff_codes(source: str, code: str) -> list[str]:
    """Return the codes ruff reports for source when only code is selected."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "snippet.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(source)
        proc = subprocess.run(
            [sys.executable, "-I", "-m", "ruff", "check", "--isolated", "--no-cache", "--select", code, "--output-format", "json", path],
            capture_output=True,
            text=True,
            check=False,
        )
    if proc.returncode not in (0, 1):
        raise AssertionError(f"ruff failed: {proc.stderr}")
    return [item["code"] for item in json.loads(proc.stdout or "[]")]


class RulePlrShapeTest(unittest.TestCase):
    def test_plr1714_reports_seeded_snippet(self):
        self.assertIn("PLR1714", ruff_codes(SNIPPETS["PLR1714"][0], "PLR1714"))

    def test_plr1714_clean_snippet_reports_none(self):
        self.assertEqual(ruff_codes(SNIPPETS["PLR1714"][1], "PLR1714"), [])

    def test_plr0912_reports_seeded_snippet(self):
        self.assertIn("PLR0912", ruff_codes(SNIPPETS["PLR0912"][0], "PLR0912"))

    def test_plr0912_clean_snippet_reports_none(self):
        self.assertEqual(ruff_codes(SNIPPETS["PLR0912"][1], "PLR0912"), [])

    def test_plr0915_reports_seeded_snippet(self):
        self.assertIn("PLR0915", ruff_codes(SNIPPETS["PLR0915"][0], "PLR0915"))

    def test_plr0915_clean_snippet_reports_none(self):
        self.assertEqual(ruff_codes(SNIPPETS["PLR0915"][1], "PLR0915"), [])


if __name__ == "__main__":
    unittest.main()
