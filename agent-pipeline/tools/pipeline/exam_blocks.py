#!/usr/bin/env python3
"""The reports of an examiner session that holds several looks: one block per look, written as soon as the look is done, so a session that dies keeps them.

    python3 -I exam_blocks.py --report PATH --block BLOCK     the script step of one look: its block becomes the report PATH of that step

The block of a look is the whole report a session of its own would have written. The session's own report says only which looks have one: a look without a
block was not examined, and nothing here calls it met."""

import argparse
import os
import sys
from collections.abc import Iterable

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir; the imports below need the tools dir
from pipeline.configuration import BLOCKED, DONE, REPORTS_DIR, VERDICT_PREFIX
from pipeline.configuration.exam_batches import EXAM_BLOCK_FILE, EXAM_LOOKS_KEY
from pipeline.configuration.step_texts import EXAM_UNPROVEN_REASON
from pipeline.configuration.verdicts import EXAMINER
from pipeline.feature_entries import entry_of_step
from pipeline.util import read_text, write_text


def block_path(stage_dir: str, rid: str, look: str) -> str:
    """-> the block that session RID of STAGE_DIR writes for LOOK."""
    return os.path.join(stage_dir, REPORTS_DIR, EXAM_BLOCK_FILE.format(rid=rid, look=look))


def reported(stage_dir: str, rid: str, looks: Iterable[str]) -> list[str]:
    """-> those of LOOKS that session RID wrote a block for."""
    return [look for look in looks if os.path.isfile(block_path(stage_dir, rid, look))]


def look_of(looks: Iterable[str], entry: object) -> str:
    """-> the one of LOOKS that judges ENTRY; without an ENTRY the only look there is; "" when that names none."""
    looks = list(looks)
    if entry is None and len(looks) == 1:
        return looks[0]
    return next((look for look in looks if entry_of_step(look) == entry), "")


def session_report(stage_dir: str, rid: str, looks: Iterable[str]) -> str:
    """-> the report of session RID itself: the first line of each block, and the looks that have none."""
    done = reported(stage_dir, rid, looks)
    rows = [f"- {look}: {read_text(block_path(stage_dir, rid, look)).partition(chr(10))[0]}" if look in done else f"- {look}: not examined" for look in looks]
    return "\n".join([VERDICT_PREFIX + DONE, f"# {EXAMINER}: {len(done)} of {len(rows)} entries examined", *rows]) + "\n"


def session_result(stage_dir: str, dispatch: dict) -> tuple[str, str]:
    """-> (verdict, reason) of the session of DISPATCH, by its blocks and not by its words: DONE when it has one. The looks without one go to a next
    session."""
    looks = dispatch[EXAM_LOOKS_KEY]
    done = reported(stage_dir, dispatch["id"], looks)
    if not done:
        return BLOCKED, EXAM_UNPROVEN_REASON
    left = [entry_of_step(look) for look in looks if look not in done]
    return DONE, f"{len(done)} of {len(looks)} entries examined" + (f"; not examined: {', '.join(left)}" if left else "")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Take the block of one look as the report of its step.")
    parser.add_argument("--report", required=True)
    parser.add_argument("--block", required=True)
    a = parser.parse_args(argv)
    text = read_text(a.block)
    write_text(a.report, text)
    print(text or f"{a.block} is gone")
    return 0 if text else 1


if __name__ == "__main__":
    sys.exit(main())
