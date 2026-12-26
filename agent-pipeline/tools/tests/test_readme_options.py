"""README.md options table: every option the launcher script parses has a row."""

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
README = REPO / "README.md"
LAUNCHER = REPO / "run.sh"
# The argument loop: the first `case "$1" in` block up to its `esac`.
ARG_LOOP_RE = re.compile(r'case "\$1" in\n(.*?)\n\s*esac', re.S)
# One case label per line, e.g. `        -h|--help) usage; exit 0 ;;`.
CASE_LABEL_RE = re.compile(r"^\s+((?:-h|--[a-z][a-z-]*)(?:\|(?:-h|--[a-z][a-z-]*))*)\)", re.M)
# An option named in a table's first cell, e.g. `--with` in `` `--with a,b` ``.
OPTION_TOKEN_RE = re.compile(r"`(-{1,2}[A-Za-z][\w-]*)")


def launcher_options(launcher_text):
    """Return the option names the launcher's argument loop parses."""
    match = ARG_LOOP_RE.search(launcher_text)
    if match is None:
        raise ValueError('run.sh has no argument loop (`case "$1" in`)')
    options = set()
    for label in CASE_LABEL_RE.findall(match.group(1)):
        options.update(label.split("|"))
    return options


def readme_table_options(readme_text):
    """Return the option names named in the first cell of any README table row."""
    options = set()
    for line in readme_text.splitlines():
        if line.startswith("|"):
            first_cell = line.split("|")[1]
            options.update(OPTION_TOKEN_RE.findall(first_cell))
    return options


class ReadmeOptionsTest(unittest.TestCase):
    def setUp(self):
        self.readme = README.read_text()
        self.launcher = LAUNCHER.read_text()

    def test_parser_finds_the_launcher_options(self):
        options = launcher_options(self.launcher)
        self.assertIn("--firewall", options)
        self.assertIn("--help", options)

    def test_every_launcher_option_has_a_row(self):
        missing = launcher_options(self.launcher) - readme_table_options(self.readme)
        self.assertEqual(set(), missing, "README.md options table has no row for these launcher options")

    def test_planted_missing_row_is_reported(self):
        # Planted case: drop the --firewall row and the check must name exactly that option.
        planted = "\n".join(line for line in self.readme.splitlines() if not line.startswith("| `--firewall`"))
        self.assertNotEqual(planted, self.readme, "the planted README did not drop the --firewall row")
        missing = launcher_options(self.launcher) - readme_table_options(planted)
        self.assertEqual({"--firewall"}, missing)


if __name__ == "__main__":
    unittest.main()
