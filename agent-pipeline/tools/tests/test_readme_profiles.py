"""README.md profile table: every item of each profiles/*.Dockerfile desc line is in that profile's row, and a gpu row exists."""

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
README = REPO / "README.md"
PROFILES = REPO / "profiles"
DESC_PREFIX = "# desc:"
FEATURE = "gpu"  # a feature row without an image (run.sh --with gpu)


def desc_items(line):
    """Return the first word of each comma item of a desc line; text in parentheses is dropped."""
    body = re.sub(r"\([^)]*\)", "", line.split(DESC_PREFIX, 1)[1])
    return [item.split()[0] for item in body.split(",") if item.split()]


def profile_desc_items():
    """Return {profile name: desc items} for each profiles/*.Dockerfile that has a desc line."""
    found = {}
    for path in sorted(PROFILES.glob("*.Dockerfile")):
        for line in path.read_text().splitlines():
            if line.startswith(DESC_PREFIX):
                found[path.name.removesuffix(".Dockerfile")] = desc_items(line)
                break
    return found


def profile_rows(text):
    """Return {name: row line} for the rows of the '## Profiles' table, keyed by the first cell."""
    match = re.search(r"^## Profiles.*?$(.*?)(?=^## |\Z)", text, flags=re.M | re.S)
    rows = {}
    for line in match.group(1).splitlines() if match else []:
        cell = re.match(r"^\|\s*`?([a-z][\w-]*)`?\s*\|", line)
        if cell and cell.group(1) != "profile":
            rows[cell.group(1)] = line
    return rows


def problems(text):
    """Return (profile, item) pairs whose item is missing from that profile's row, and (FEATURE, 'row') if no gpu row."""
    rows = profile_rows(text)
    found = []
    for name, items in profile_desc_items().items():
        found += [(name, item) for item in items if item not in rows.get(name, "")]
    if FEATURE not in rows:
        found.append((FEATURE, "row"))
    return found


class ProfileTableTest(unittest.TestCase):
    def setUp(self):
        self.text = README.read_text()

    def test_every_desc_item_in_its_row(self):
        self.assertEqual(problems(self.text), [], "README.md profile table lacks items from a profiles/ desc line")

    def test_gpu_row_exists(self):
        self.assertIn(FEATURE, profile_rows(self.text), "README.md Profiles table has no gpu row")

    def test_missing_ninja_detected(self):
        # Mutation: without ninja in the cpp row the same check must report it.
        mutated = re.sub(r"ninja, ", "", self.text, count=1)
        self.assertIn(("cpp", "ninja"), problems(mutated))


if __name__ == "__main__":
    unittest.main()
