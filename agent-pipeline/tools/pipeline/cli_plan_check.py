"""cs-plan check command: the marked check report and `check --fix` (plan_fix.fix_stage before the check). Split out of cli_plan. The removed `rewave` command only refuses (cmd_rewave_removed)."""

import sys

from . import plan_check_feature, plan_check_stage, plan_check_task, plan_fix
from . import plan_files as pf
from .plan_problem import Problem, level_mark
from .plan_refusal import rules_of


def cmd_rewave_removed(_a) -> int:
    print("cs-plan rewave is removed: tasks are ordered with --depends (edit-task --id N --depends M); nothing written", file=sys.stderr)
    return 2


def report_check(d, n, probs):
    """Print the check of folder D: each finding with its level mark, errors first, then a summary of both counts; -> exit code 2 on an error."""
    probs = [*probs, *plan_check_feature.request_problems(d), *plan_check_feature.ci_drift_warnings(d)]
    if not probs:
        print(f"OK {n} tasks")
        return 0
    marked = [(level_mark(Problem.parse(p)), p) for p in probs]
    for mark, p in sorted(marked, key=lambda x: x[0] != "error"):  # stable sort: errors first, file order kept within each level
        print(f"[{mark}] {p}")
    errors = sum(1 for mark, _ in marked if mark == "error")
    print(f"SUMMARY: {errors} error(s), {len(marked) - errors} advisory")
    for line in rules_of(p for mark, p in marked if mark == "error"):
        print(line)
    return 2 if errors else 0


def cmd_check(a) -> int:
    if bool(a.stage) == bool(a.feature):
        raise pf.PlanError("check needs exactly one of --stage / --feature")
    if a.fix and not a.stage:
        raise pf.PlanError("check --fix repairs one stage: use --stage")
    d = pf.stage_dir(a) if a.stage else pf.feature_dir(a)
    if a.fix:
        fixed, notes = plan_fix.fix_stage_report(d, plan_check_task.repo_of(d))
        for tid in fixed:
            print(f"fixed: {tid} Predicted paths grew")
        for line in notes:
            print(line)
    n, probs = plan_check_stage.check_stage(d) if a.stage else plan_check_feature.check_feature(a, d)
    return report_check(d, n, probs)
