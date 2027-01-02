"""Plan review: a headless plan-reviewer reads the plan, writes a report with a VERDICT line and GAP lines; architect fix rounds on FAIL, each followed by a re-review.

The core is pure: `run_review` takes `dispatch(model, kind) -> report text` and `fix(report text)` as callables, so the session wiring lives with the caller."""

import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from .briefs_text import BASH_NOTE, report_ask
from .configuration import (
    BLOCKED,
    DONE,
    FAIL,
    PLAN_EXTRA_TASKS_ALLOWED,
    PLAN_FILE,
    PLAN_REVIEW_MODEL_HEAVY,
    PLAN_REVIEW_MODEL_LIGHT,
    PLAN_REVIEW_ROUNDS,
    PLAN_REVIEW_SMALL_MAX_TASKS,
    REPORT_WRITE_CMD,
    REQUEST_FILE,
    TASKS_FILE,
    WORK_DIR,
    allowed,
)
from .configuration.status_marks import MARK_GAP_TASKS
from .verdicts import block_int, stricter_verdict

logger = logging.getLogger(__name__)

KIND_PHASE, KIND_TASK, KIND_COVER, KIND_SINGLE = "phase", "task", "cover", "single"
REVIEW_KINDS = (KIND_PHASE, KIND_TASK, KIND_COVER, KIND_SINGLE)

VERDICT_DONE, VERDICT_FAIL, VERDICT_BLOCKED = "DONE", "FAIL", "BLOCKED"
VERDICT_EMPTY, VERDICT_ERROR = "", "ERROR"
_REVIEW_VERDICTS = (VERDICT_DONE, VERDICT_FAIL, VERDICT_BLOCKED)

_VERDICT_RE = re.compile(r"^VERDICT:\s*(DONE|FAIL|BLOCKED)\b", re.M)
_GAP_TASKS_RE = re.compile(r"^GAP-TASKS:\s*(\d+)", re.M)
_GAP_RE = re.compile(r"^GAP:.*$", re.M)

# what each kind reviews; one entry per kind (adding a kind is one line here plus its model rule)
_KIND_SCOPE = {
    KIND_PHASE: "the phase plan: its phases, goals, done-when checks and dependencies",
    KIND_TASK: "the task plan of one phase: each task's paths, test command, done text and pattern",
    KIND_COVER: "the last phase: whether the plan covers every requirement of the request; list missing tasks as GAP lines",
    KIND_SINGLE: "the whole one-phase plan: phases, tasks, paths, test commands and done texts",
}


@dataclass
class ReviewResult:
    verdict: str
    gaps: list[str] = field(default_factory=list)
    model: str = ""
    rounds: int = 0


def parse_verdict(text: str | None) -> str:
    """-> DONE | FAIL | BLOCKED from the last `VERDICT:` line that starts a line, raised to the status block's word when that is stricter; '' when there is none."""
    found = _VERDICT_RE.findall(text or "")
    return stricter_verdict(found[-1] if found else VERDICT_EMPTY, text or "", _REVIEW_VERDICTS)


def parse_gaps(text: str | None) -> list[str]:
    """-> the `GAP:` lines of the report, in order."""
    return _GAP_RE.findall(text or "")


def parse_gap_tasks(text: str | None) -> int:
    """-> n from the `GAP-TASKS: n` line, else the count of `GAP:` lines; the status block's gap_tasks when it is larger (the count never goes down)."""
    m = _GAP_TASKS_RE.findall(text or "")
    count = int(m[-1]) if m else len(parse_gaps(text))
    block = block_int(text or "", MARK_GAP_TASKS)
    return max(count, block) if block is not None else count


def review_model(kind: str, n_tasks: int = 0) -> str:
    """-> model for one review: cover is heavy, phase and task light, single by its task count."""
    if kind in (KIND_PHASE, KIND_TASK):
        return PLAN_REVIEW_MODEL_LIGHT
    if kind == KIND_COVER:
        return PLAN_REVIEW_MODEL_HEAVY
    if kind == KIND_SINGLE:
        return PLAN_REVIEW_MODEL_LIGHT if n_tasks <= PLAN_REVIEW_SMALL_MAX_TASKS else PLAN_REVIEW_MODEL_HEAVY
    raise ValueError(f"unknown review kind: {kind!r}")


def cover_over(current_tasks: int, gap_tasks: int, limit: int, extra: int = PLAN_EXTRA_TASKS_ALLOWED) -> bool:
    """True when the plan plus the tasks the cover review adds goes over limit + extra (equal is allowed). Advice: a finished plan is kept."""
    return current_tasks + gap_tasks > limit + extra


UI_INPUT_CHECK = "The stage has the ui flag: run Check 1 of your agent file too."


_CONTRADICTION_RE = re.compile(r"^GAP:\s*contradiction\b", re.I)


def _report_ask(report_path: str, words: str) -> str:
    """How the plan-reviewer writes its report to REPORT_PATH with one of the verdict WORDS."""
    return report_ask("your report", words, report_path, f"{REPORT_WRITE_CMD} --report {report_path}")


def build_prompt(kind: str, feature: str, report_path: str, ui: bool = False, root: str = ".") -> str:
    """Prompt for the plan-reviewer: reads those of the request, Plan.md and TASKS.md of the feature that are in its plan folder below ROOT, writes the
    report to report_path.
    ui: the stage has the ui flag; then the prompt adds UI_INPUT_CHECK."""
    if kind not in _KIND_SCOPE:
        raise ValueError(f"unknown review kind: {kind!r}")
    folder = os.path.join(WORK_DIR, feature)
    ui_check = f"{UI_INPUT_CHECK}\n" if ui else ""
    files = [path for name in (REQUEST_FILE, PLAN_FILE, TASKS_FILE) if os.path.isfile(os.path.join(root, path := os.path.join(folder, name)))]
    return (
        f"Review the plan of feature {feature}. Scope: {_KIND_SCOPE[kind]}.\n"
        f"Read {', '.join(files) or f'the plan files in {folder}'}.\n"
        "An Inputs path that is the Outputs of a task the reader lists in Depends: is not missing: the plan makes it. Do not report it.\n"
        f"{BASH_NOTE.strip()}\n"
        f"{ui_check}{_report_ask(report_path, allowed(DONE, FAIL, BLOCKED))}"
    )


def build_gap_prompt(feature: str, report_path: str, gaps: list[str]) -> str:
    """Prompt for the plan-reviewer after the fix of the named GAPS: it looks at these gaps only, so the check ends and does not start a new review."""
    folder = os.path.join(WORK_DIR, feature)
    named = "\n".join(gaps)
    return (
        f"Review the plan of feature {feature} (folder {folder}). It was changed to close the gaps below. "
        f"Check these gaps only, no other part of the plan.\n{named}\n"
        "Repeat the GAP line of each gap that is still open, word for word, and add what is missing. "
        "Write no other GAP line.\n"
        "The verdict is DONE when all are closed, FAIL when one is open.\n"
        f"{_report_ask(report_path, allowed(DONE, FAIL))}"
    )


def gap_fix_note(gaps: list[str]) -> str:
    """The text that asks the architect to close the named GAPS and to leave the rest of the plan as it is."""
    named = "\n".join(gaps)
    return f"The plan review still finds the gaps below after its fix round. Close exactly these and change nothing else in the plan:\n{named}\n"


def _close_gaps(kind: str, result: ReviewResult, close: Callable[[str, list[str]], str]) -> ReviewResult:
    """CLOSE(model, gaps) fixes the gaps of RESULT and gives the report of a check of these gaps. -> DONE when it finds all closed, else FAIL with the open
    gaps; without a readable verdict every gap counts as open."""
    try:
        report = close(result.model, result.gaps)
    except Exception:
        logger.exception("plan review %s: the fix of %d named gap(s) failed", kind, len(result.gaps))
        return replace(result, rounds=result.rounds + 1)
    verdict, gaps = parse_verdict(report), parse_gaps(report)
    if verdict == VERDICT_DONE and not gaps:
        return ReviewResult(VERDICT_DONE, [], result.model, result.rounds + 1)
    return replace(result, gaps=gaps or result.gaps, rounds=result.rounds + 1)


def _review_rounds(
    kind: str,
    dispatch: Callable[[str, str], str],
    fix: Callable[[str], object],
    n_tasks: int,
    limit: int,
) -> ReviewResult:
    """One review, then up to PLAN_REVIEW_ROUNDS fix rounds: FAIL -> fix(report), then dispatch again to re-review.

    The verdict and gaps come from the last review. Never raises on a bad report: an empty or garbled verdict returns '' at once; a DONE with a contradiction
    GAP counts as FAIL;
    a dispatch or fix exception returns ERROR."""
    model = review_model(kind, n_tasks)
    try:
        report = dispatch(model, kind)
    except Exception:
        logger.exception("plan review %s: dispatch failed", kind)
        return ReviewResult(VERDICT_ERROR, model=model)
    rounds = 0
    while True:
        verdict = parse_verdict(report)
        gaps = parse_gaps(report)
        if verdict == VERDICT_DONE and any(_CONTRADICTION_RE.match(gap) for gap in gaps):
            verdict = VERDICT_FAIL  # a reported contradiction never passes: both texts reach a dev otherwise
        if kind == KIND_COVER and cover_over(n_tasks, more := parse_gap_tasks(report), limit):
            logger.warning("plan review cover: %d tasks and %d for the gaps are over the limit of %d; the plan is kept", n_tasks, more, limit)
        if kind == KIND_COVER and verdict == VERDICT_BLOCKED:
            return ReviewResult(VERDICT_BLOCKED, gaps, model, rounds)
        if verdict != VERDICT_FAIL:
            if verdict == VERDICT_EMPTY:
                logger.warning("plan review %s: no VERDICT line in report", kind)
            return ReviewResult(verdict, gaps, model, rounds)
        if rounds >= PLAN_REVIEW_ROUNDS:
            break
        try:
            fix(report)
        except Exception:
            logger.exception("plan review %s: fix round %d failed", kind, rounds + 1)
            return ReviewResult(VERDICT_ERROR, gaps, model, rounds)
        rounds += 1
        try:
            report = dispatch(model, kind)
        except Exception:
            logger.exception("plan review %s: re-review %d failed", kind, rounds)
            return ReviewResult(VERDICT_ERROR, gaps, model, rounds)
    logger.warning("plan review %s: FAIL, %d gap(s) left after %d fix round(s)", kind, len(gaps), rounds)
    return ReviewResult(VERDICT_FAIL, gaps, model, rounds)


def run_review(
    kind: str,
    dispatch: Callable[[str, str], str],
    fix: Callable[[str], object],
    n_tasks: int = 0,
    limit: int = 0,
    close: Callable[[str, list[str]], str] | None = None,
) -> ReviewResult:
    """The review with its fix rounds (_review_rounds), then one step for just the gaps still left (CLOSE, see _close_gaps; None = no such step)."""
    result = _review_rounds(kind, dispatch, fix, n_tasks, limit)
    return _close_gaps(kind, result, close) if close and result.verdict == VERDICT_FAIL and result.gaps else result
