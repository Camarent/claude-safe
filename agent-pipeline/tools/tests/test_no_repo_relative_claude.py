"""No tracked text file names a repo-relative moved item (the legacy pipeline dir + "/" + one item).

The scan is REPO_REL_MOVED_RE over every tracked UTF-8 text file, except CHANGELOG.md (history). Undecodable files are skipped.
Decoy units check that scan_text ignores home-prefixed forms and reports the repo-relative form.
"""

import subprocess
import sys
import unittest
from collections.abc import Iterable
from pathlib import Path

# Run alone through ptest, the tools dir (parent of tests/) is not on sys.path: put it there before importing pipeline.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.configuration.pipeline_src import LEGACY_PIPELINE_SRC_DIR, REPO_REL_MOVED_RE
from tests.repo_layout import repo_root

ROOT = repo_root(__file__)
EXEMPT = frozenset({"CHANGELOG.md"})
HOME_DECOYS = (
    "/" + "root" + "/" + LEGACY_PIPELINE_SRC_DIR + "/tools/x",
    "~/" + LEGACY_PIPELINE_SRC_DIR + "/agents/x",
    "$HOME/" + LEGACY_PIPELINE_SRC_DIR + "/bin/x",
)


def scan_text(lines: Iterable[str]) -> list[int]:
    """Return the 1-based numbers of the lines that match REPO_REL_MOVED_RE."""
    return [n for n, line in enumerate(lines, 1) if REPO_REL_MOVED_RE.search(line)]


def tracked_text_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout.decode("utf-8")
    return [ROOT / name for name in out.split("\0") if name and name not in EXEMPT]


def file_hits() -> list[str]:
    found = []
    for path in tracked_text_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, IsADirectoryError):
            continue
        rel = path.relative_to(ROOT).as_posix()
        found += [f"{rel}:{n}" for n in scan_text(text.splitlines())]
    return found


class NoRepoRelativeMovedItemTest(unittest.TestCase):
    def test_tracked_files_name_no_repo_relative_moved_item(self):
        self.assertEqual(file_hits(), [], "name the moved item under agent-pipeline/ (or ~/.claude/), not the legacy repo-relative path")

    def test_decoy_home_forms_are_not_hits(self):
        for decoy in HOME_DECOYS:
            with self.subTest(decoy=decoy):
                self.assertEqual(scan_text([decoy]), [])

    def test_decoy_repo_relative_form_is_a_hit(self):
        self.assertEqual(scan_text([LEGACY_PIPELINE_SRC_DIR + "/tools/x"]), [1])

    def test_scan_reports_line_numbers(self):
        self.assertEqual(scan_text(["ok", LEGACY_PIPELINE_SRC_DIR + "/bin/x", "ok"]), [2])


if __name__ == "__main__":
    unittest.main()
