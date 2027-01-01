"""The plan review of one phase of a feature: the reviewer session, the architect's fix sessions and the check after them."""

import os
from dataclasses import dataclass

from . import claude, plan_check, plan_check_stage, plan_criteria, plan_review
from . import session as session_mod
from .briefs_text import report_ask
from .configuration import BLOCKED, DONE, PLAN_REVIEW_GAPS_FILE, PLAN_REVIEW_REPORT_FILE, allowed, project
from .configuration.entry_flow import CRITERIA_RULE
from .configuration.limits_run import PLAN_GAP_FIX_KEY
from .configuration.verdicts import ARCHITECT, PLAN_REVIEWER
from .feature_entries import stage_entries
from .plan_files import tasks_path
from .plan_run import PLAN_FIX, PLAN_REPORT_FILE
from .report_input import reports_env
from .tasks import parse_flags
from .util import read_text, write_text


@dataclass(frozen=True, slots=True)
class PhasePlan:
    """The plan under review: its stage name, its folder, the prompt the architect wrote it from and its task count."""

    stage: str
    folder: str
    prompt: str
    tasks: int


def review(a, plan: PhasePlan, kind: str) -> list[str]:
    """Plan review after the checks pass: one reviewer report, one architect fix round on FAIL, one step for the gaps still left, then a re-check.
    -> problems ([] = go on). The cover review may refuse the plan (BLOCKED: another phase is needed); leftover gaps go to PLAN_REVIEW_GAPS_FILE and the phase
    continues."""
    report_path = os.path.join(plan.folder, PLAN_REVIEW_REPORT_FILE)
    ui = parse_flags(tasks_path(plan.folder))["ui"]
    cfg = project(a.dir)
    lost: list[str] = []  # criteria of an entry that went with their task in a fix round

    def ask_reviewer(model, prompt) -> str:
        args = claude.claude_args(PLAN_REVIEWER, model, None, prompt, a.dir)
        session_mod.session_of(a)(args, a.dir, None, role=PLAN_REVIEWER, env_extra=reports_env([report_path]))
        return read_text(report_path)

    def architect(note) -> str:
        path = os.path.abspath(os.path.join(plan.folder, PLAN_REPORT_FILE))
        write_text(path, "")  # the report of an earlier session must not read as this one's
        ask = report_ask("your report", allowed(DONE, BLOCKED), path)
        text = f"{plan.prompt}\n\n{note}\nRun `plan.py check --stage {plan.stage}` until it prints OK.\n{ask}"
        args = claude.claude_args(ARCHITECT, None, None, text, a.dir)
        env = {**session_mod.report_env(ARCHITECT, path, PLAN_FIX), **session_mod.plan_env(ARCHITECT, plan.folder)}
        session_mod.session_of(a)(args, a.dir, None, role=PLAN_FIX, env_extra=env)
        return read_text(path)

    def ask_architect(note) -> None:
        """A gap round: the criteria of the backlog entries hold over it (plan_criteria.hold)."""
        before = plan_criteria.snapshot(plan.folder)
        report = architect(f"{note}\n{CRITERIA_RULE}")
        lost.extend(plan_criteria.hold(plan.folder, stage_entries(a.dir, a.feature), before, report, architect))

    def dispatch(model, k) -> str:
        return ask_reviewer(model, plan_review.build_prompt(k, a.feature, report_path, ui=ui))

    def fix(report) -> None:
        ask_architect(f"The plan review found these gaps; fix them in the task files:\n{report}")

    def close(model, gaps) -> str:
        ask_architect(plan_review.gap_fix_note(gaps))
        return ask_reviewer(model, plan_review.build_gap_prompt(a.feature, report_path, gaps))

    limit = int(cfg.get("max_tasks") or 0)
    res = plan_review.run_review(kind, dispatch, fix, n_tasks=plan.tasks, limit=limit, close=close if cfg.get(PLAN_GAP_FIX_KEY) else None)
    if kind == plan_review.KIND_COVER and res.verdict == plan_review.VERDICT_BLOCKED:
        return [f"plan-review BLOCKED: another phase needed: {'; '.join(res.gaps[:10]) or 'the cover review found the request does not fit this plan'}"]
    if res.rounds:
        _, found = plan_check_stage.check_stage(plan.folder)
        probs = plan_check.errors_of(found)
        if probs:
            return probs
    if gaps := [*res.gaps, *lost]:
        write_text(os.path.join(plan.folder, PLAN_REVIEW_GAPS_FILE), "\n".join(gaps) + "\n")
        print(f"plan-review {kind}: {len(gaps)} gap(s) left, written to {PLAN_REVIEW_GAPS_FILE}:\n" + "\n".join(gaps[:10]), flush=True)
    return []
