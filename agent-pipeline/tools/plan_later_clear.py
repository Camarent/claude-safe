#!/usr/bin/env python3
"""Later-clear: remove the later-notes bullets that a landed stage cleared.

    python3 -I agent-pipeline/tools/plan_later_clear.py --match TEXT [--match TEXT ...]   (run from the workspace root)

Removes every bullet of LATER_NOTES_PATH that contains one of the --match texts, keeps all other lines, and prints the number of bullets removed. The file is written only when a bullet was removed."""

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir
from pipeline.configuration import LATER_NOTES_PATH

BULLET_PREFIX = "- "  # a later-notes entry starts with this mark


def _is_cleared(line: str, needles: Sequence[str]) -> bool:
    return line.startswith(BULLET_PREFIX) and any(needle in line for needle in needles)


def clear_later_notes(workspace: Path, needles: Sequence[str]) -> int:
    """Remove the bullets of workspace's later-notes file that contain a needle; return how many were removed.

    Raises ValueError when no needle is given or one is empty (an empty needle would match every bullet).
    A missing later-notes file has nothing to clear and returns 0.
    """
    if not needles or any(not needle for needle in needles):
        raise ValueError("clear_later_notes needs at least one non-empty --match text")
    path = workspace / LATER_NOTES_PATH
    if not path.is_file():
        return 0
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [line for line in lines if not _is_cleared(line, needles)]
    removed = len(lines) - len(kept)
    if removed:
        path.write_text("".join(kept), encoding="utf-8")
    return removed


def main(argv: Sequence[str] | None = None, workspace: Path | None = None) -> int:
    ap = argparse.ArgumentParser(description="Remove the later-notes bullets a landed stage cleared.")
    ap.add_argument("--match", action="append", required=True, metavar="TEXT", help="a bullet containing TEXT is removed; repeat for each cleared item")
    args = ap.parse_args(argv)
    removed = clear_later_notes(workspace or Path.cwd(), args.match)
    print(f"removed {removed} bullet(s) from {LATER_NOTES_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
