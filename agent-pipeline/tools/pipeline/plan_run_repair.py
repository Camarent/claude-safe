"""plan_run repairs: script fixes of the plan check problems before a plan-fix architect session.

An oversize stage is converted to phases and Test lines are autofixed; also the stage folders they walk. Split out of plan_run.
"""

import os
import re

from .configuration import PLAN_FILE
from .plan_check_task import repo_of
from .plan_convert import convert_stage_to_phases
from .plan_files import TASK_FIELDS, feature_dir, read_phases
from .plan_phases import PlanError
from .plan_problem import Problem
from .plan_test_autofix import autofix_stage
from .plan_testrun import build_cmds_of, testrun_stage
from .util import read_text, write_text

PHASE_SIZE_KIND = "phase-size"  # problem kind of plan_check_notes: a stage outside phases/ holds more tasks than phase_size
TEST_LINE_KINDS = ("test-line", "testrun")  # problem kinds a script autofix of the Test lines can clear (plan_test_autofix)
TEST_FIELD = TASK_FIELDS["test"] or "Test: "  # "Test: " prefix of a task's Test: line (plan_files.TASK_FIELDS)


def stage_dirs(a) -> list[str]:
    """-> the stage folders of the plan: each phase folder when Plan.md exists, else the one stage."""
    d = feature_dir(a)
    return [os.path.join(d, "phases", p["dir"]) for p in read_phases(a)] if os.path.exists(os.path.join(d, PLAN_FILE)) else [d]


def testrun_problems(a) -> list[str]:
    """-> problems of `testrun` over every stage of the plan (Plan.md: each phase folder; else the one stage), run once per Test line."""
    return [p for sd in stage_dirs(a) for p in testrun_stage(sd, repo_of(sd), build=build_cmds_of(repo_of(sd)))[1]]


def _write_tests(d, tid, values) -> None:
    """Rewrite the Test: lines of task TID in stage folder D to VALUES, in file order (the edit callable of autofix_stage)."""
    path = os.path.join(d, f"{tid}.md")
    left = iter(values)
    write_text(path, re.sub(r"(?m)^" + re.escape(TEST_FIELD.rstrip()) + r"[ \t]*.*$", lambda _m: TEST_FIELD + next(left), read_text(path)))


def autofix_tests(a) -> bool:
    """Script autofix (plan_test_autofix) of the Test lines of every stage of the plan. -> True when it fixed a line."""
    fixed = []
    for sd in stage_dirs(a):
        fixed += autofix_stage(sd, repo_of(sd), lambda tid, values, sd=sd: _write_tests(sd, tid, values))
    return bool(fixed)


def convert_oversize(a) -> bool:
    """Cut a stage over phase_size into phases (plan_convert) instead of a plan-fix session.
    -> True when it converted; a PlanError is printed, the plan stays."""
    try:
        return convert_stage_to_phases(a) is not None
    except PlanError as ex:
        print(f"plan: cannot convert the stage to phases: {ex}")
        return False


def script_repair(a, probs) -> bool:
    """Script repairs of the check problems PROBS before a plan-fix session: an oversize stage is converted to phases,
    Test lines are autofixed. -> True when a repair ran (the caller checks again)."""
    kinds = {Problem.parse(p).kind for p in probs}
    converted = convert_oversize(a) if PHASE_SIZE_KIND in kinds else False
    fixed = autofix_tests(a) if kinds & set(TEST_LINE_KINDS) else False
    return converted or fixed
