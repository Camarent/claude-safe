#!/usr/bin/env python3
"""Script steps of an examiner's second look (exam_again): no model call.

    python3 -I exam_rerun.py rerun --dir D --stage S audit-exam-L7 [audit-exam-L8 ...]   run the scripts of the earlier findings, write record and fix diff
    python3 -I exam_rerun.py verdict --dir D --stage S --report PATH audit-exam-L7       write the FIXES report of a finding its script still shows

Prints `VERDICT: DONE` with one line per finding (and one when the scripts ran without a whole sandbox), or the FIXES report it wrote."""

import argparse
import os
import sys

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir; the imports below need the tools dir
from pipeline import exam_again
from pipeline.configuration import DONE, VERDICT_PREFIX, project
from pipeline.exam_scripts import sandbox_note
from pipeline.tool_entry import exit_code
from pipeline.util import paths, read_jsonl, write_text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The scripts of an examiner, run again after the fix round.")
    parser.add_argument("command", choices=("rerun", "verdict"))
    parser.add_argument("--dir", default=".")
    parser.add_argument("--stage", required=True)
    parser.add_argument("--report", help="verdict: the report file to write")
    parser.add_argument("looks", nargs="+", help="the first-look steps")
    a = parser.parse_args(argv)
    a.dir = os.path.abspath(a.dir)
    if a.command == "verdict":
        text = exam_again.still_report(a, a.looks[0], *exam_again.asked_of_look(a, a.looks[0]))
        write_text(a.report, text)
        print(text)
        return 0
    evs, cfg = read_jsonl(paths(a)[1]), project(a.dir)
    lines = [f"{look} {name}: {s.state}: {s.said}" for look, shown in exam_again.rerun(a, cfg, a.looks, evs).items() for name, s in shown.items()]
    print("\n".join([VERDICT_PREFIX + DONE, *filter(None, [sandbox_note() if lines else ""]), *lines]))
    return 0


if __name__ == "__main__":
    sys.exit(exit_code("exam_rerun", main, verdict=True))
