#!/usr/bin/env python3
"""Script steps of an examiner's second look (exam_again): no model call.

    python3 -I exam_rerun.py rerun --dir D --stage S audit-exam-L7 [audit-exam-L8 ...]   run the scripts of the earlier findings, write record and fix diff
    python3 -I exam_rerun.py verdict --dir D --stage S --report PATH audit-exam-L7       write the FIXES report of a finding its script still shows
    python3 -I exam_rerun.py met --last --dir D --stage S --report PATH audit-exam-L7    write the CLEAN report when each script says the fault is gone
    python3 -I exam_rerun.py plan --dir D --stage S --step fix-plan-1                    write one fix task per finding the step was asked for
    python3 -I exam_rerun.py check --dir D --stage S --finding E1 audit-exam-L7          run one script on the checkout it is called in: the Test line of a task
    python3 -I exam_rerun.py rerun --last --step exam-late --dir D --stage S audit-exam-L7    before landing: when its scripts ran on an older commit

`--last`: after the extra round, not the first one. `rerun` and `plan` print `VERDICT: DONE` with one line per finding or task (`rerun` one more when the
scripts ran without a whole sandbox), `verdict` and `met` the report they wrote. `check` exits 0 only when the script says that the fault
is gone, and PROOF_NOT_RUN_EXIT when it could not run."""

import argparse
import os
import sys

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir; the imports below need the tools dir
from pipeline import exam_again, exam_fix, exam_last, gate_hide
from pipeline.configuration import DONE, VERDICT_PREFIX, project
from pipeline.configuration.entry_flow import RERUN_FIXED, RERUN_NOT_RUN
from pipeline.configuration.exam_fixes import PROOF_NOT_RUN_EXIT
from pipeline.exam_scripts import sandbox_note
from pipeline.tool_entry import exit_code
from pipeline.util import paths, read_jsonl, write_text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The scripts of an examiner, run again after the fix round.")
    parser.add_argument("command", choices=("rerun", "verdict", "met", "plan", "check"))
    parser.add_argument("--dir", default=".")
    parser.add_argument("--stage", required=True)
    parser.add_argument("--last", action="store_true", help="rerun, verdict: after the extra round")
    parser.add_argument("--report", help="verdict, met: the report file to write")
    parser.add_argument("--step", default="", help="plan: the fix-plan step; rerun: the step before landing")
    parser.add_argument("--finding", help="check: the finding id")
    parser.add_argument("looks", nargs="*", help="the first-look steps")
    a = parser.parse_args(argv)
    a.dir = os.path.abspath(a.dir)
    rnd = exam_again.LAST_ROUND if a.last else exam_again.FIRST_ROUND
    if a.command == "plan":
        print("\n".join([VERDICT_PREFIX + DONE, *exam_fix.write_plan(a, a.step)]))
        return 0
    if a.command == "check":
        shown = exam_fix.check(a, a.looks[0], a.finding, os.getcwd())
        print(f"{a.looks[0]} {a.finding}: {shown.state}: {shown.said}")
        return {RERUN_FIXED: 0, RERUN_NOT_RUN: PROOF_NOT_RUN_EXIT}.get(shown.state, 1)
    if a.command in ("verdict", "met"):
        asked, drops = exam_again.asked_of_look(a, a.looks[0], rnd)
        text = exam_last.met_report(a, a.looks[0], asked) if a.command == "met" else exam_again.still_report(a, a.looks[0], asked, drops)
        text = gate_hide.masked(text)
        write_text(a.report, text)
        print(text)
        return 0
    evs, cfg = read_jsonl(paths(a)[1]), project(a.dir)
    ran = exam_again.rerun(a, cfg, a.looks, evs, rnd, a.step)
    lines = [f"{look} {name}: {s.state}: {s.said}" for look, shown in ran.items() for name, s in shown.items()]
    print("\n".join([VERDICT_PREFIX + DONE, *filter(None, [sandbox_note() if lines else ""]), *lines]))
    return 0


if __name__ == "__main__":
    sys.exit(exit_code("exam_rerun", main, verdict=True))
