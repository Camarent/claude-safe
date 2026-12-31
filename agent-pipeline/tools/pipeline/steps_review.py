"""Review-outcome branching of the per-task state machine (what a reviewer report dispatches next), the dev-DONE routing (quality run, task
gates, `Gates:` line, review), and the script dispatches of the pre-review, the report preflight and the test run. The moved names are
re-exported by steps.py. This module never imports pipeline.steps: the dispatch helper `dispatch_task` and the test-run limit REVIEW_EXTRA_ROUNDS
stay in steps.py and are passed in as arguments (`disp`, `extra_rounds`) to the reviewer branch; the dispatch helpers live in steps_dispatch."""

import hashlib
import json
import os
import shlex
import sys
from collections.abc import Callable
from dataclasses import dataclass

from .briefs import ENV_DRY_NO_CCN, plan_fix_prompt, qualityrun_on, testrun_on
from .configuration import (
    AFFECTED_EMPTY_EXITS_KEY,
    AFFECTED_SOURCE_ROOT_KEY,
    AFFECTED_TEST_CMD_KEY,
    ARCHITECT,
    CAUSE_DOCFIX,
    CAUSE_EMPTY_DIFF,
    CAUSE_JOB_CHECK,
    CAUSE_PREFLIGHT,
    CAUSE_PREREVIEW,
    CAUSE_RELATED_TESTS,
    CAUSE_SCOPE,
    CHANGED_TESTS_MAX_KEY,
    CODE_CHECK_ERROR,
    CODE_NO_REPORT,
    DIFF_SHA_LEN,
    DOCFIX_REPEAT_FAILS,
    DONE,
    EMPTY_DIFF_EXEMPT_TYPES,
    EMPTY_DIFF_WHY,
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    EXTRA_ROUND_WHY,
    FAIL,
    JOB_CHECK_CMD_KEY,
    JOB_CHECK_WHY,
    NIT_PASS_WHY,
    NIT_TIER_ROUNDS,
    PASS,
    PREREVIEW_DIFF_CHARS,
    PREREVIEW_WHY,
    RELATED_TESTS_OFF_LINE,
    RELATED_TESTS_WHY,
    SCOPE_WHY,
    TASK_GATES_WHY,
    TEST_RUN_WHY,
    WORK_DIR,
    gates_of,
    project,
    tool_cmd,
)
from .configuration.status_marks import MARK_DIFF_SHA, MARK_FINDINGS_ERROR, MARK_GATES_LINE, MARK_NIT_ONLY
from .configuration.turn_limits import REVIEWER_TURNS_KEY
from .configuration.verdicts import REVIEWER
from .e1 import is_exact_fix
from .event_cause import reason_code, script_ids
from .event_links import ran_for
from .nits_store import NITS_ERROR_KEY
from .plan_files import paths_in
from .report_marks import marks
from .report_preflight import PREFLIGHT_WHY, diff_paths, done_line
from .steps_dispatch import disp_reviewer, dispatch_task, is_report, no_commit_ask, prereview_on, step_limit, task_gates_on, task_type, tries_used_up
from .steps_docfix import DOCFIX_WHY, repeated_pair
from .steps_history import extra_rounds_ran, failed_review_reports, hint, plan_error, reviewer_reports, spec_conflict
from .util import paths, read_text, work_path, write_text
from .verdicts import unchecked_of
from .worktrees import deliverable_texts, files_sha, job_diff, job_info, uncommitted_diff


def review_script(task, rid, why, cmd) -> dict:
    return {"action": "dispatch", "id": rid, "agent": "script", "model": None, "task": task["id"], "role": "script", "why": why, "prompt": cmd}


def _extra_round(a, task, mine, rid, disp) -> dict | None:
    """One extra dev round after the last failed review round: one rework file with the verbatim text of every failed review; the model is e1.model_for's."""
    fails = failed_review_reports(mine)
    f = work_path(os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage), f"reviews-all-{task['id']}-{rid}.md", create=True)
    write_text(f, "".join(f"## review {i}\n{read_text(e['file'])}\n" for i, e in enumerate(fails, 1)))
    d = disp(a, task, rid, "dev", rework=f, mine=mine)
    d["why"] = "; ".join(x for x in (d.get("why"), EXTRA_ROUND_WHY) if x)  # the log keeps the reason; extra_rounds_ran counts these dispatches
    return d


def _reviewer_verdict_action(a, task, mine, rid, last, disp):
    """The action for a reviewer ESCALATE (E4 ask to the lead, E1(c) Sonnet reviewer) or a SPEC-CONFLICT line (ask to the lead); None otherwise."""
    if last["verdict"] == ESCALATE and reviewer_reports(mine, ESCALATE) > 1:  # E4: a second reviewer ESCALATE blocks to the lead
        return {
            "action": "ask_main",
            "message": f"{task['id']}: second reviewer ESCALATE blocks to the lead: {last.get('reason', '')}; findings {last['file']}" + hint(a, task["id"]),
        }
    if last["verdict"] == ESCALATE:  # E1(c): a reviewer ESCALATE sends the task to the Sonnet reviewer (e1.model_for)
        return disp(a, task, rid, "reviewer", mine=mine)
    if (spec := spec_conflict(last)) is not None:  # SPEC-CONFLICT: the Done line contradicts the plan; the lead amends the task file, no round
        return {
            "action": "ask_main",
            "message": f"{task['id']}: reviewer SPEC-CONFLICT, the Done line contradicts the plan: {spec}; findings {last['file']}" + hint(a, task["id"]),
        }
    return None


def _findings_error_action(a, task, mine, rid, last, disp):
    """A reviewer report whose status block findings list is malformed (MARK_FINDINGS_ERROR, never a PASS): one free reviewer re-run, no round
    counted; a second malformed report of the task goes to the lead. None when the findings list is well formed."""
    error = marks(last)[MARK_FINDINGS_ERROR]
    if not error:
        return None
    malformed = [e for e in mine if e["ev"] == EV_REPORT and e["role"] == REVIEWER and marks(e)[MARK_FINDINGS_ERROR]]
    if len(malformed) > 1:
        return {
            "action": "ask_main",
            "message": f"{task['id']}: second malformed findings list of the reviewer, blocks to the lead: {error}; findings {last['file']}"
            + hint(a, task["id"]),
        }
    return disp(a, task, rid, REVIEWER, free=True, mine=mine)


def nits_ask(a, task, last) -> dict | None:
    """The ask_main of a reviewer report whose nits file was not stored (cli_orch.cmd_report sets NITS_ERROR_KEY): no item is lost silently. None otherwise."""
    if not last.get(NITS_ERROR_KEY):
        return None
    return {
        "action": "ask_main",
        "message": f"{task['id']}: nits of review {last['id']} not stored: {last[NITS_ERROR_KEY]}; findings {last['file']}" + hint(a, task["id"]),
    }


def _check_error_again(last) -> bool:
    """True when the reviewer report LAST is a FAIL with the CHECK-ERROR reason code."""
    return last["verdict"] == FAIL and reason_code(last) == CODE_CHECK_ERROR


def _second_failure_ask(a, task, last) -> dict | None:
    """The ask_main of a reviewer whose auto retry (cli_orch_verdicts) failed the same way: a CHECK-ERROR or no report gives a dev no defect to work on."""
    if _check_error_again(last):
        return _check_error_ask(a, task, last)
    if last["verdict"] != FAIL or reason_code(last) != CODE_NO_REPORT:
        return None
    return {
        "action": "ask_main",
        "message": f"{task['id']}: the reviewer ended twice with no report, so nothing was reviewed (a session cut at its turn cap leaves none, see "
        f"`{REVIEWER_TURNS_KEY}`); output {last['file']}" + hint(a, task["id"]),
    }


def _check_error_ask(a, task, last) -> dict:
    """The ask_main of a reviewer CHECK-ERROR again after the automatic re-run: the harness check and the reviewer disagree."""
    return {
        "action": "ask_main",
        "message": f"{task['id']}: reviewer CHECK-ERROR again after the automatic re-run: the harness check and the reviewer disagree; report {last['file']}"
        + hint(a, task["id"]),
    }


@dataclass(frozen=True, slots=True)
class ReviewerDeps:
    """The injected seams of a reviewer report: the dispatch helper, the extra dev rounds allowed after the failed rounds, and the event log writer."""

    disp: Callable
    extra_rounds: int
    log: Callable


def after_reviewer(a, task, mine, rid, s, last, deps: ReviewerDeps) -> dict | None:
    if (act := _reviewer_verdict_action(a, task, mine, rid, last, deps.disp)) is not None:
        return act
    if (act := _findings_error_action(a, task, mine, rid, last, deps.disp)) is not None:
        return act
    if (ask := _second_failure_ask(a, task, last)) is not None:
        return ask
    if (why := plan_error(last)) is not None:
        return _plan_fix(a, task, mine, rid, last, why)
    if last["verdict"] in (FAIL, ESCALATE):
        return _fail_or_escalate(a, task, mine, rid, s, last, deps)
    return None


def _fail_or_escalate(a, task, mine, rid, s, last, deps: ReviewerDeps) -> dict | None:
    """A reviewer FAIL or ESCALATE that no earlier branch took: the docs fix, the nit pass, an extra round, the lead, or the dev rework."""
    if last["verdict"] == FAIL and (d := _docfix_dispatch(a, task, mine, rid, last)) is not None:
        return d
    if (
        last["verdict"] == FAIL and s.rounds >= NIT_TIER_ROUNDS and marks(last)[MARK_NIT_ONLY] and not unchecked_of(read_text(last["file"]))
    ):  # nits only after N failed rounds: no defect left, PASS with the nits as notes
        return _nit_pass(a, task, mine, rid, last, deps.log)
    if s.rounds >= (limit := step_limit(a, "MAX_ROUNDS")):
        if extra_rounds_ran(mine) < deps.extra_rounds and (last["verdict"] == ESCALATE or is_exact_fix(last)):  # a plain FAIL goes to the lead
            return _extra_round(a, task, mine, rid, deps.disp)
        return {
            "action": "ask_main",
            "message": f"{task['id']}: review failed {s.rounds} rounds (limit {limit}); findings {last['file']}" + hint(a, task["id"]),
        }
    # first FAIL: Haiku rework; Sonnet once the failed rounds passed HAIKU_REWORK_TRIES (e1.model_for, event a)
    return deps.disp(a, task, rid, "dev", rework=last["file"], mine=mine)


def _nit_pass(a, task, mine, rid, last, log):
    """A nit-only reviewer FAIL after the failed rounds: a PASS report event with the report file as its notes, so the task passes (None). Its nits are stored by the report (nits_store.report_nits), not filed into the backlog. No extra round, no lead."""
    log(
        paths(a)[1],
        {
            "ev": EV_REPORT,
            "id": rid,
            "task": task["id"],
            "role": "reviewer",
            "verdict": PASS,
            "reason": NIT_PASS_WHY,
            "why": NIT_PASS_WHY,
            "file": last["file"],
        },
    )


def _plan_fix(a, task, mine, rid, last, why) -> dict:
    """Reviewer PLAN-ERROR: one architect round on the task file (not a dev try), then the reviewer runs again; a second plan error goes to the lead."""
    if any(e["ev"] == EV_DISPATCH and e["role"] == ARCHITECT for e in mine):
        return {
            "action": "ask_main",
            "message": f"{task['id']}: plan error again after the architect fix: {why}; findings {last['file']}" + hint(a, task["id"]),
        }
    return {
        "free": True,
        "action": "dispatch",
        "id": rid,
        "agent": ARCHITECT,
        "model": None,
        "task": task["id"],
        "role": ARCHITECT,
        "prompt": plan_fix_prompt(a, task, rid, why, last["file"]),
        "why": "reviewer found a plan error in the task file",
    }


def _docfix_dispatch(a, task, mine, rid, last) -> dict | None:
    """A reviewer FAIL that repeats one docs-only one-line finding (the same `old -> new` line in the last two FAIL reports): a script applies it, then the reviewer runs again. None otherwise; once per task."""
    if script_ids(mine, CAUSE_DOCFIX):
        return None
    fails = failed_review_reports(mine)
    if len(fails) < DOCFIX_REPEAT_FAILS or fails[-1]["id"] != last["id"]:
        return None
    pair = repeated_pair(read_text(fails[-2]["file"]), read_text(fails[-1]["file"]))
    if pair is None:
        return None
    path, old, new = pair
    return review_script(
        task, rid, DOCFIX_WHY, f"{tool_cmd('pipeline/steps_docfix.py')} --file {shlex.quote(path)} --old {shlex.quote(old)} --new {shlex.quote(new)}"
    )


def run_test_script(a, task, rid, why=f"{TEST_RUN_WHY} (the task's Test lines in its worktree); FAIL goes back to the dev") -> dict:
    return review_script(
        task,
        rid,
        why,
        f"{tool_cmd('testrun.py')} --stage {a.stage} --task {task['id']} --dir {getattr(a, 'dir', '.')}",
    )


def _gates_rework(a, task, mine, rid) -> dict | None:
    """A dev DONE report without a `Gates:` line while the project configures gates: back to the dev (a try, like any rework) with a note; None otherwise."""
    if os.environ.get(ENV_DRY_NO_CCN) or task_gates_on(a) or not gates_of(project(getattr(a, "dir", "."))):  # the dry run writes no real dev reports
        return None
    rep = next((e for e in reversed(mine) if e["ev"] == EV_REPORT and e.get("role") == "dev" and e["verdict"] == DONE), None)
    if rep is None or marks(rep)[MARK_GATES_LINE]:
        return None
    f = work_path(os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage), f"gates-{task['id']}-{rid}.md", create=True)
    write_text(
        f,
        f"Your report {rep['file']} has no `Gates:` line. Run every gate listed in your brief (or say SKIPPED with the reason), then report one line: "
        "`Gates: <name> RAN <result>; <name> SKIPPED <why>; ...`.\n",
    )
    return dispatch_task(a, task, rid, "dev", rework=f, mine=mine)


def taskgates_script(a, task, rid) -> dict:
    return review_script(
        task,
        rid,
        f"{TASK_GATES_WHY}: full gate set in the job worktree; FAIL goes back to the dev",
        f"{tool_cmd('audit/taskgates.py')} --stage {a.stage} --task {task['id']} --dir {getattr(a, 'dir', '.')}",
    )


def quality_or_review(a, task, mine, rid, s) -> dict | None:
    """Advisory quality run (lints/analysis of the touched files and repos), once per task, after the tests are green: findings go to the dev as one
    recommended extra round, never to the lead; later rounds and clean runs go on to the review. A missing `Gates:` line comes first."""
    if (
        task_gates_on(a) and len(s.gate_ids) < s.dev_done and not is_report(a, task)
    ):  # the driver runs the full gate set once per dev DONE (the script skips unchanged content)
        return taskgates_script(a, task, rid)
    back = _gates_rework(a, task, mine, rid)
    if back:
        return back
    if qualityrun_on(a) and not s.qual_ids and not is_report(a, task):
        return review_script(
            task,
            rid,
            "quality run (audit tools on the touched files, advisory); FAIL gives the dev one recommended extra round",
            f"{tool_cmd('audit/qualityrun.py')} --stage {a.stage} --task {task['id']} --dir {getattr(a, 'dir', '.')}",
        )
    return to_review(a, task, mine, rid)


def to_review(a, task, mine, rid) -> dict | None:
    """The job check (script, when job_check_cmd is set), then the report preflight (script, when the task has a Done line), then the scope list,
    the local pre-review and the paid reviewer."""
    return (
        _job_check_script(a, task, mine, rid)
        or _review_check_script(a, task, mine, rid)
        or _preflight_script(a, task, mine, rid)
        or scope_or_review(a, task, mine, rid)
    )


def _job_check_followup(a, task, mine, rid, last):
    """The job check's verdict: FAIL -> the dev reworks, a free round (no review round); DONE -> on to the preflight and the review. None for other reports."""
    if last["id"] not in script_ids(mine, CAUSE_JOB_CHECK):
        return None
    if last["verdict"] == FAIL:
        return dispatch_task(a, task, rid, "dev", rework=last["file"], free=True, mine=mine)
    return to_review(a, task, mine, rid)


def _review_check_script(a, task, mine, rid):
    """The review checks by script, once per dev DONE each: the empty-diff check (not for Type report or research), then the related-tests check
    (skipped once its FAILs reached PREREVIEW_FREE_ROUNDS: the task goes on). The related-tests check runs the project's affected_test_cmd;
    unset, it prints RELATED_TESTS_OFF_LINE and passes. None when neither is due or the job worktree is off."""
    last_done = max((i for i, e in enumerate(mine) if e["ev"] == EV_REPORT and e.get("role") == "dev" and e.get("verdict") == DONE), default=-1)
    full = getattr(a, "orch_events", None) or mine
    if last_done < 0:
        return None
    info = job_info(a, task["id"], create=False)
    if not info:
        return None
    if task_type(a, task) not in EMPTY_DIFF_EXEMPT_TYPES and not ran_for(full, mine, mine[last_done], CAUSE_EMPTY_DIFF):
        return _review_check(a, task, rid, "empty", EMPTY_DIFF_WHY, info)
    if not ran_for(full, mine, mine[last_done], CAUSE_RELATED_TESTS) and len(_script_fails(a, task, mine, CAUSE_RELATED_TESTS)) < step_limit(
        a, "PREREVIEW_FREE_ROUNDS"
    ):
        cfg = project(getattr(a, "dir", "."))
        test_cmd = cfg[AFFECTED_TEST_CMD_KEY]
        if not test_cmd:
            sys.stderr.write(f"{RELATED_TESTS_OFF_LINE}\n")
            return None
        args = {"test-cmd": json.dumps(test_cmd), "empty-exits": json.dumps(cfg[AFFECTED_EMPTY_EXITS_KEY]), "source-root": cfg[AFFECTED_SOURCE_ROOT_KEY]}
        if not testrun_on(a):  # no test run step before this check: it runs the changed test files too
            args["changed-max"] = json.dumps(cfg[CHANGED_TESTS_MAX_KEY])
        return _review_check(a, task, rid, "tests", RELATED_TESTS_WHY, info, args)
    return None


def _review_check(a, task, rid, check, why, info, args=None):
    """The dispatch of one review check (`check`: empty or tests) in the job worktree of INFO, against its job base. ARGS holds the
    options of the tests check ({name: value}): the project's test commands, their nothing-to-run exits and its source root."""
    options = "".join(f" --{name} {shlex.quote(value)}" for name, value in (args or {}).items())
    worktree = shlex.quote(info["root"])
    base = shlex.quote(info["base"])
    cmd = f"{tool_cmd('pipeline/review_checks.py')} --check {check} --worktree {worktree} --base {base}{options}"
    return review_script(task, rid, why, cmd)


def _review_check_followup(a, task, mine, rid, last):
    """A review check's verdict: DONE -> on to the next check, the preflight and the review. FAIL -> the dev reworks as a free round; an empty
    diff after more than PREREVIEW_FREE_ROUNDS send-backs asks the main agent (never the reviewer)."""
    if last["verdict"] == DONE:
        return to_review(a, task, mine, rid)
    fails = _script_fails(a, task, mine, CAUSE_EMPTY_DIFF)
    if last["id"] in script_ids(mine, CAUSE_EMPTY_DIFF) and len(fails) > step_limit(a, "PREREVIEW_FREE_ROUNDS"):
        return {
            "action": "ask_main",
            "message": f"{task['id']}: the job diff is still empty after {len(fails) - 1} send-backs; decide: commit the work by hand, `orch.py retry`, or `orch.py skip`; finding {last['file']}",
        }
    return dispatch_task(a, task, rid, "dev", rework=last["file"], free=True, mine=mine)


def _job_check_script(a, task, mine, rid):
    """The job-check dispatch: the project's job_check_cmd run in the task's job worktree. None when job_check_cmd is not set, the task has no job
    worktree, no dev DONE report, the check already ran after the last dev DONE, or it already sent the task back PREREVIEW_FREE_ROUNDS times."""
    d = getattr(a, "dir", ".")
    if not project(d)[JOB_CHECK_CMD_KEY]:
        return None
    last_done = max((i for i, e in enumerate(mine) if e["ev"] == EV_REPORT and e.get("role") == "dev" and e.get("verdict") == DONE), default=-1)
    full = getattr(a, "orch_events", None) or mine
    if (
        last_done < 0
        or ran_for(full, mine, mine[last_done], CAUSE_JOB_CHECK)
        or len(_script_fails(a, task, mine, CAUSE_JOB_CHECK)) >= step_limit(a, "PREREVIEW_FREE_ROUNDS")
    ):
        return None
    info = job_info(a, task["id"], create=False)
    if not info:
        return None
    return review_script(task, rid, JOB_CHECK_WHY, f"{tool_cmd('pipeline/worktree_check.py')} --dir {shlex.quote(d)} --worktree {shlex.quote(info['root'])}")


def scope_or_review(a, task, mine, rid) -> dict | None:
    """The scope-list script once per dev DONE, then the local pre-review (if on) and the paid reviewer."""
    return _scope_script(a, task, mine, rid) or _prereview_or_review(a, task, mine, rid)


def _scope_script(a, task, mine, rid):
    """The scope-list dispatch: the files the job changed outside the Predicted paths, into the stage's reports folder. Its verdict is always DONE,
    so it never sends the task back. None when no dev DONE yet or the scope list already ran after the last dev DONE (a dev DONE that a
    preflight FAIL sent back never reaches it)."""
    last_done = max((i for i, e in enumerate(mine) if e["ev"] == EV_REPORT and e.get("role") == "dev" and e.get("verdict") == DONE), default=-1)
    full = getattr(a, "orch_events", None) or mine
    if last_done < 0 or ran_for(full, mine, mine[last_done], CAUSE_SCOPE):
        return None
    return review_script(task, rid, SCOPE_WHY, f"{tool_cmd('pipeline/scope_list.py')} --stage {a.stage} --task {task['id']} --dir {getattr(a, 'dir', '.')}")


def after_gate(a, task, mine, rid, last) -> dict | None:
    """After the scope list (any verdict, it never sends the task back): the local pre-review and the reviewer. After the job check: its verdict
    (_job_check_followup). None for every other report."""
    if last["id"] in script_ids(mine, CAUSE_SCOPE):
        return _prereview_or_review(a, task, mine, rid)
    if last["id"] in script_ids(mine, CAUSE_EMPTY_DIFF, CAUSE_RELATED_TESTS):
        return _review_check_followup(a, task, mine, rid, last)
    return _job_check_followup(a, task, mine, rid, last)


def _preflight_script(a, task, mine, rid) -> dict | None:
    """The report preflight dispatch: the dev report checked against the task's Done line by script. None when the task has no Done line,
    no dev report, or the preflight already sent the task back PREREVIEW_FREE_ROUNDS times (the same cap as the pre-review)."""
    brief = work_path(os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage), task["id"] + ".md")
    rep = next((e["file"] for e in reversed(mine) if e["ev"] == EV_REPORT and e.get("role") == "dev" and e.get("file")), "")  # the dev report, not a script's
    if not rep or not done_line(read_text(brief)) or len(_script_fails(a, task, mine, CAUSE_PREFLIGHT)) >= step_limit(a, "PREREVIEW_FREE_ROUNDS"):
        return None
    changed = "".join(f" --changed {shlex.quote(p)}" for p in diff_paths(_pre_review_diff(a, task)))
    earlier_reps = dict.fromkeys(e["file"] for e in mine if e["ev"] == EV_REPORT and e.get("role") == "dev" and e.get("file") and e["file"] != rep)
    earlier = "".join(f" --earlier {shlex.quote(p)}" for p in earlier_reps)  # the task's earlier dev reports: a mutation one names still counts
    return review_script(
        task,
        rid,
        PREFLIGHT_WHY,
        f"{tool_cmd('pipeline/report_preflight.py')} --brief {shlex.quote(brief)} --report {shlex.quote(rep)}{changed}{earlier}",
    )


def _script_fails(a, task, mine, *causes) -> list:
    """The FAIL reports of this task's script dispatches whose cause is one of `causes`, over the whole event log (an auto-retry does not reset them)."""
    full = [e for e in (getattr(a, "orch_events", None) or mine) if e.get("task") == task["id"]]
    ids = script_ids(full, *causes)
    return [e for e in full if e["ev"] == EV_REPORT and e["id"] in ids and e["verdict"] == FAIL]


def _prereview_or_review(a, task, mine, rid) -> dict | None:
    """The local pre-review (if on) before each paid review, then the paid reviewer. The pre-review is skipped once the dev used its last try, so
    the local model can never keep a task away from the paid reviewer (Haiku, Haiku, Sonnet, Sonnet: each earlier try faces the gate)."""
    if prereview_on(a) and not tries_used_up(a, mine, "dev") and not _prereview_done(a, task, mine):
        return review_script(
            task,
            rid,
            f"{PREREVIEW_WHY} (lp review); FAIL goes back to the dev",
            f"{tool_cmd('localmodel/prereview.py')} --stage {a.stage} --task {task['id']} --dir {getattr(a, 'dir', '.')}",
        )
    return no_commit_ask(a, task, mine) or disp_reviewer(a, task, rid, mine)


def _prereview_done(a, task, mine) -> bool:
    """True when another pre-review is pointless: it already sent the task back PREREVIEW_FREE_ROUNDS times (counted over the whole event log, an auto-retry does
    not reset it), or the dev's rework left the diff as it was when the last pre-review FAILed (no new commit)."""
    fails = _script_fails(a, task, mine, CAUSE_PREREVIEW)
    if len(fails) >= step_limit(a, "PREREVIEW_FREE_ROUNDS"):
        return True
    sha = marks(fails[-1])[MARK_DIFF_SHA] if fails else ""
    if not sha:
        return False
    diff = _pre_review_diff(a, task)
    if diff and hashlib.sha256(diff.encode("utf-8")).hexdigest()[:DIFF_SHA_LEN] == sha:
        return True
    return _files_unchanged(a, task, sha)


def _pre_review_diff(a, task) -> str:
    """The diff the pre-review hashed: the job worktree's, else the uncommitted one in the main checkout."""
    diff = job_diff(a, task["id"], PREREVIEW_DIFF_CHARS)
    if diff:
        return diff
    repo = getattr(a, "dir", ".")
    return uncommitted_diff(repo, paths_in(read_text(work_path(os.path.join(repo, WORK_DIR, a.stage), task["id"] + ".md"))))


def _files_unchanged(a, task, sha) -> bool:
    """True when the task's deliverable files hash to `sha` (file-mode pre-review FAILed on exactly these)."""
    repo = getattr(a, "dir", ".")
    texts = deliverable_texts(paths_in(read_text(work_path(os.path.join(repo, WORK_DIR, a.stage), task["id"] + ".md"))), repo)
    return bool(texts) and files_sha(texts) == sha
