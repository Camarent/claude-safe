"""Review-outcome branching of the per-task state machine (what a reviewer report dispatches next), the dev-DONE routing (quality run, task
gates, `Gates:` line, review), and the script dispatches of the scope list, the report preflight and the test run. The moved names are
re-exported by steps.py. This module never imports pipeline.steps: the dispatch helper `dispatch_task` and the test-run limit REVIEW_EXTRA_ROUNDS
stay in steps.py and are passed in as arguments (`disp`, `extra_rounds`) to the reviewer branch; the dispatch helpers live in steps_dispatch."""

import json
import os
import shlex
import sys
from collections.abc import Callable
from dataclasses import dataclass

from .briefs import ENV_DRY_NO_CCN, qualityrun_on, testrun_on
from .configuration import (
    AFFECTED_TEST_CMD_KEY,
    CAUSE_DOCFIX,
    CAUSE_EMPTY_DIFF,
    CAUSE_PREFLIGHT,
    CAUSE_RELATED_TESTS,
    CAUSE_SCOPE,
    CHANGED_TESTS_MAX_KEY,
    CODE_CHECK_ERROR,
    CODE_NO_REPORT,
    CODE_NO_TURN,
    CODE_UNANSWERED,
    DOCFIX_REPEAT_FAILS,
    DONE,
    EMPTY_DIFF_EXEMPT_TYPES,
    EMPTY_DIFF_WHY,
    ESCALATE,
    EV_REPORT,
    FAIL,
    MAX_ROUNDS,
    NIT_PASS_WHY,
    NIT_TIER_ROUNDS,
    PASS,
    RELATED_TESTS_OFF_LINE,
    RELATED_TESTS_WHY,
    REVIEW_CHECK_FREE_ROUNDS,
    SCOPE_WHY,
    TASK_GATES_WHY,
    TEST_RUN_WHY,
    WORK_DIR,
    gates_of,
    project,
    tool_cmd,
)
from .configuration.red_brief import RED_RECORD_FLAG
from .configuration.status_marks import MARK_FINDINGS_ERROR, MARK_GATES_LINE, MARK_NIT_ONLY
from .configuration.step_texts import EXTRA_ROUND_BRIEF, EXTRA_ROUND_FAILED
from .configuration.turn_limits import REVIEWER_TURNS_KEY, UNFINISHED_KEY
from .configuration.verdicts import REVIEWER
from .event_cause import reason_code, script_ids
from .event_links import ran_for
from .nits_store import NITS_ERROR_KEY
from .plan_files import may_end_without_commit
from .red_record import record_path
from .report_marks import marks
from .report_preflight import PREFLIGHT_WHY, changed_tests, done_line, earlier_dev_reports
from .steps_dispatch import (
    as_extra_round,
    disp_reviewer,
    dispatch_task,
    extra_rounds_used,
    is_report,
    no_commit_ask,
    plan_fix,
    reviews_file,
    task_gates_on,
    task_type,
)
from .steps_docfix import DOCFIX_WHY, repeated_pair
from .steps_history import failed_review_reports, hint, plan_error, reviewer_reports, spec_conflict
from .util import paths, read_text, work_path, write_text
from .worktrees import job_diff, job_info


def review_script(task, rid, why, cmd) -> dict:
    return {"action": "dispatch", "id": rid, "agent": "script", "model": None, "task": task["id"], "role": "script", "why": why, "prompt": cmd}


def _extra_round(a, task, mine, rid, disp) -> dict | None:
    """The one extra dev round after the last failed review round: a rework file with what to do, the verbatim text of every failed review and the job's
    current diff."""
    fails = failed_review_reports(mine)
    f = reviews_file(a, task, rid)
    reviews = "".join(f"## review {i}\n{read_text(e['file'])}\n" for i, e in enumerate(fails, 1))
    diff = job_diff(a, task["id"])
    write_text(f, f"{EXTRA_ROUND_BRIEF}\n{reviews}## current diff of the job (a long one is cut: read the rest in the job worktree)\n{diff}\n")
    return as_extra_round(disp(a, task, rid, "dev", rework=f, mine=mine))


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
    if last["verdict"] == FAIL and reason_code(last) == CODE_UNANSWERED:  # the report holds nothing a dev could fix
        return {
            "action": "ask_main",
            "message": f"{task['id']}: the reviewer said PASS twice and left earlier findings without an answer; report {last['file']}" + hint(a, task["id"]),
        }
    if last["verdict"] != FAIL or reason_code(last) not in (CODE_NO_REPORT, CODE_NO_TURN):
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
        return plan_fix(a, task, mine, rid, last, f"plan error again after the architect fix: {why}; findings {last['file']}", why)
    if last["verdict"] in (FAIL, ESCALATE):
        return _fail_or_escalate(a, task, mine, rid, s, last, deps)
    return None


def _fail_or_escalate(a, task, mine, rid, s, last, deps: ReviewerDeps) -> dict | None:
    """A reviewer FAIL or ESCALATE that no earlier branch took: the docs fix, the nit pass, an extra round, the lead, or the dev rework."""
    if last["verdict"] == FAIL and (d := _docfix_dispatch(a, task, mine, rid, last)) is not None:
        return d
    if (
        last["verdict"] == FAIL and s.rounds >= NIT_TIER_ROUNDS and marks(last)[MARK_NIT_ONLY] and not last.get(UNFINISHED_KEY)
    ):  # nits only after N failed rounds: no defect left, PASS with the nits as notes
        return _nit_pass(a, task, mine, rid, last, deps.log)
    if s.rounds >= MAX_ROUNDS:
        used = extra_rounds_used(a, task, mine)
        if used < deps.extra_rounds:  # never the lead before a stronger session tried
            return _extra_round(a, task, mine, rid, deps.disp)
        also = EXTRA_ROUND_FAILED if used else ""
        return {
            "action": "ask_main",
            "message": f"{task['id']}: review failed {s.rounds} rounds (limit {MAX_ROUNDS}{also}); findings {last['file']}" + hint(a, task["id"]),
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


def _origin_option(a, rid) -> str:
    """-> the option that names the record of step RID beside its report (red_record)."""
    report = work_path(os.path.join(os.path.abspath(getattr(a, "dir", ".")), WORK_DIR, a.stage), f"report-{rid}.md")
    return f" {RED_RECORD_FLAG} {shlex.quote(record_path(report))}"


def run_test_script(a, task, rid, why=f"{TEST_RUN_WHY} (the task's Test lines in its worktree); FAIL goes back to the dev") -> dict:
    return review_script(
        task,
        rid,
        why,
        f"{tool_cmd('testrun.py')} --stage {a.stage} --task {task['id']} --dir {getattr(a, 'dir', '.')}{_origin_option(a, rid)}",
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
        f"{tool_cmd('audit/taskgates.py')} --stage {a.stage} --task {task['id']} --dir {getattr(a, 'dir', '.')}{_origin_option(a, rid)}",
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
    """The review checks (script), then the report preflight (script, when the task has a Done line), then the scope list and the reviewer."""
    return _review_check_script(a, task, mine, rid) or _preflight_script(a, task, mine, rid) or scope_or_review(a, task, mine, rid)


def _review_check_script(a, task, mine, rid):
    """The review checks by script, once per dev DONE each: the empty-diff check (not for Type report or research), then the related-tests check
    (skipped once its FAILs reached REVIEW_CHECK_FREE_ROUNDS: the task goes on). The related-tests check runs the project's affected_test_cmd;
    unset, it prints RELATED_TESTS_OFF_LINE and passes. None when neither is due or the job worktree is off."""
    last_done = max((i for i, e in enumerate(mine) if e["ev"] == EV_REPORT and e.get("role") == "dev" and e.get("verdict") == DONE), default=-1)
    full = getattr(a, "orch_events", None) or mine
    if last_done < 0:
        return None
    info = job_info(a, task["id"], create=False)
    if not info:
        return None
    if task_type(a, task) not in EMPTY_DIFF_EXEMPT_TYPES and not ran_for(full, mine, mine[last_done], CAUSE_EMPTY_DIFF):
        flags = " --allow-empty" if may_end_without_commit(getattr(a, "dir", "."), a.stage, task["id"]) else ""
        return _review_check(a, task, rid, "empty", EMPTY_DIFF_WHY, info, flags=flags)
    if not ran_for(full, mine, mine[last_done], CAUSE_RELATED_TESTS) and len(_script_fails(a, task, mine, CAUSE_RELATED_TESTS)) < REVIEW_CHECK_FREE_ROUNDS:
        cfg = project(getattr(a, "dir", "."))
        test_cmd = cfg[AFFECTED_TEST_CMD_KEY]
        if not test_cmd:
            sys.stderr.write(f"{RELATED_TESTS_OFF_LINE}\n")
            return None
        args = {"test-cmd": json.dumps(test_cmd)}
        if not testrun_on(a):  # no test run step before this check: it runs the changed test files too
            args["changed-max"] = json.dumps(cfg[CHANGED_TESTS_MAX_KEY])
        return _review_check(a, task, rid, "tests", RELATED_TESTS_WHY, info, args)
    return None


def _review_check(a, task, rid, check, why, info, args=None, flags=""):
    """The dispatch of one review check (`check`: empty or tests) in the job worktree of INFO, against its job base. ARGS holds the
    options of the tests check ({name: value}): the project's test commands and the most changed test files. FLAGS is the text of the value-less options."""
    options = "".join(f" --{name} {shlex.quote(value)}" for name, value in (args or {}).items())
    worktree = shlex.quote(info["root"])
    base = shlex.quote(info["base"])
    cmd = f"{tool_cmd('pipeline/review_checks.py')} --check {check} --worktree {worktree} --base {base}{options}{flags}"
    return review_script(task, rid, why, cmd)


def _review_check_followup(a, task, mine, rid, last):
    """A review check's verdict: DONE -> on to the next check, the preflight and the review. FAIL -> the dev reworks as a free round; an empty
    diff after more than REVIEW_CHECK_FREE_ROUNDS send-backs asks the main agent (never the reviewer)."""
    if last["verdict"] == DONE:
        return to_review(a, task, mine, rid)
    fails = _script_fails(a, task, mine, CAUSE_EMPTY_DIFF)
    if last["id"] in script_ids(mine, CAUSE_EMPTY_DIFF) and len(fails) > REVIEW_CHECK_FREE_ROUNDS:
        return {
            "action": "ask_main",
            "message": f"{task['id']}: the job diff is still empty after {len(fails) - 1} send-backs; decide: commit the work by hand, `orch.py retry`, or `orch.py skip`; finding {last['file']}",
        }
    return dispatch_task(a, task, rid, "dev", rework=last["file"], free=True, mine=mine)


def scope_or_review(a, task, mine, rid) -> dict | None:
    """The scope-list script once per dev DONE, then the reviewer."""
    return _scope_script(a, task, mine, rid) or _review_or_ask(a, task, mine, rid)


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
    """After the scope list (any verdict, it never sends the task back): the reviewer. After a review check: its verdict. None for every other report."""
    if last["id"] in script_ids(mine, CAUSE_SCOPE):
        return _review_or_ask(a, task, mine, rid)
    if last["id"] in script_ids(mine, CAUSE_EMPTY_DIFF, CAUSE_RELATED_TESTS):
        return _review_check_followup(a, task, mine, rid, last)
    return None


def _preflight_script(a, task, mine, rid) -> dict | None:
    """The report preflight dispatch: the dev report checked against the task's Done line and the job's change by script. `cs-report write` refuses
    such a report in the dev's own session, so this one is the backstop for a report written another way. None when the task has no Done line, no dev
    report, or the preflight already sent the task back REVIEW_CHECK_FREE_ROUNDS times."""
    brief = work_path(os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage), task["id"] + ".md")
    rep = next((e["file"] for e in reversed(mine) if e["ev"] == EV_REPORT and e.get("role") == "dev" and e.get("file")), "")  # the dev report, not a script's
    if not rep or not done_line(read_text(brief)) or len(_script_fails(a, task, mine, CAUSE_PREFLIGHT)) >= REVIEW_CHECK_FREE_ROUNDS:
        return None
    changed = "".join(f" --changed {shlex.quote(p)}" for p in changed_tests(a, task["id"]))
    earlier = "".join(f" --earlier {shlex.quote(p)}" for p in earlier_dev_reports(mine, rep))  # a mutation one of them names still counts
    return review_script(
        task,
        rid,
        PREFLIGHT_WHY,
        f"{tool_cmd('pipeline/report_preflight.py')} --brief {shlex.quote(brief)} --report {shlex.quote(rep)}{changed}{earlier}"
        f" --dir {shlex.quote(getattr(a, 'dir', '.'))} --stage {shlex.quote(a.stage)} --task {shlex.quote(task['id'])}",
    )


def _script_fails(a, task, mine, *causes) -> list:
    """The FAIL reports of this task's script dispatches whose cause is one of `causes`, over the whole event log (an auto-retry does not reset them)."""
    full = [e for e in (getattr(a, "orch_events", None) or mine) if e.get("task") == task["id"]]
    ids = script_ids(full, *causes)
    return [e for e in full if e["ev"] == EV_REPORT and e["id"] in ids and e["verdict"] == FAIL]


def _review_or_ask(a, task, mine, rid) -> dict | None:
    """The reviewer, or the ask when the rework of the last reviewer FAIL added no commit."""
    return no_commit_ask(a, task, mine) or disp_reviewer(a, task, rid, mine)
