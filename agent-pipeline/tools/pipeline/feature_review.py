"""The plan review of one phase of a feature: the reviewer session, the architect's fix sessions and the check after them."""

import os
from dataclasses import dataclass

from . import claude, metrics, plan_check, plan_check_stage, plan_criteria, plan_review, scratch
from . import session as session_mod
from .briefs_text import scratch_note
from .configuration import PLAN_REVIEW_GAPS_FILE, PLAN_REVIEW_REPORT_FILE, project
from .configuration.entry_flow import CRITERIA_RULE
from .configuration.limits_run import PLAN_GAP_FIX_KEY
from .configuration.verdicts import ARCHITECT, PLAN_REVIEWER
from .ctx import Ctx
from .feature_entries import stage_entries
from .plan_files import tasks_path
from .plan_run import PLAN_FIX, PLAN_REVIEW
from .report_input import reports_env
from .run import Run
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
    own = scratch.made_scratch(plan.folder, a.dir)
    c, phase = Ctx(Run(stage=a.feature, dir=a.dir, session=getattr(a, "session", None))), os.path.basename(plan.folder)

    def ask_reviewer(model, prompt) -> str:
        args = claude.claude_args(PLAN_REVIEWER, model, None, prompt + scratch_note(own), a.dir, scratch=own)
        u = session_mod.session_of(a)(args, a.dir, None, role=PLAN_REVIEWER, env_extra=reports_env([report_path]))
        report = read_text(report_path)
        metrics.session_line(c, PLAN_REVIEW, PLAN_REVIEWER, model, u, verdict=plan_review.parse_verdict(report), task=phase)
        return report

    def ask_architect(note) -> None:
        before = plan_criteria.snapshot(plan.folder)
        text = f"{plan.prompt}\n\n{note}\n{CRITERIA_RULE}\nRun `plan.py check --stage {plan.stage}` until it prints OK."
        args = claude.claude_args(ARCHITECT, None, None, text, a.dir, scratch=own)
        u = session_mod.session_of(a)(args, a.dir, None, role=PLAN_FIX, env_extra=session_mod.plan_env(ARCHITECT, plan.folder))
        metrics.session_line(c, PLAN_FIX, ARCHITECT, None, u, task=phase)
        plan_criteria.note(plan.folder, stage_entries(a.dir, a.feature), before)

    def dispatch(model, k) -> str:
        return ask_reviewer(model, plan_review.build_prompt(k, a.feature, report_path, ui=ui, root=a.dir))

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
    if res.gaps:
        write_text(os.path.join(plan.folder, PLAN_REVIEW_GAPS_FILE), "\n".join(res.gaps) + "\n")
        print(f"plan-review {kind}: {len(res.gaps)} gap(s) left, written to {PLAN_REVIEW_GAPS_FILE}:\n" + "\n".join(res.gaps[:10]), flush=True)
    return []
