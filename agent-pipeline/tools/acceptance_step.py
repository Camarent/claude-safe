#!/usr/bin/env python3
"""acceptance_step: run the Plan.md acceptance commands from a fresh worktree of the stage branch, no model.

    python3 -I /root/.claude/tools/acceptance_step.py --dir WORKSPACE --stage S --name FEATURE_OR_STAGE

Writes .work/<stage>/acceptance.md (PASS/FAIL/MANUAL per checklist line), removes the worktree, prints `VERDICT: DONE`, `VERDICT: PASS-WITH-MANUAL` (automatic checks passed, eyes: items left for the lead), `VERDICT: FAIL` or `VERDICT: BLOCKED` (a command timed out: `timed out, not verified`) and the lines."""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir
from pipeline.acceptance import claude_reviewer, qrun_runner, run
from pipeline.examiner import examines
from pipeline.util import add_common_args


def main(argv=None, runner=qrun_runner):
    ap = argparse.ArgumentParser()
    add_common_args(ap, stage=True)
    ap.add_argument("--name", required=True)
    a = ap.parse_args(argv)
    d = os.path.abspath(a.dir)
    v, text = run(
        d, a.stage, a.name, runner=runner, reviewer=None if examines(d, a.stage) else claude_reviewer(d, a.stage)
    )  # an examiner per entry judges the manual items by running code
    print(f"VERDICT: {v}\n{text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
