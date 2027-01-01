"""Per-task state machine (dev -> reviewer rounds), step dicts and the parallel-phase runner."""

import os

from . import maincheck, plan_fix_check, rebase_fix, stale_base, steps_review, steps_verify
from .briefs import testrun_on
from .classify import PLAN, STOP, classify_test_run, env_failure, nothing_selected
from .configuration import (
    AFFECTED_EMPTY_EXITS_KEY,
    ARCHITECT,
    BLOCKED,
    CAUSE_DOCFIX,
    CAUSE_ENV_REPAIR_GATES,
    CAUSE_ENV_REPAIR_TEST,
    CAUSE_ESCALATION_GATE,
    CAUSE_PLAN_FIX_CHECK,
    CAUSE_PREFLIGHT,
    CAUSE_TASK_GATES,
    CAUSE_TEST_RUN,
    CAUSE_VERIFY,
    DONE,
    ESCALATE,
    EV_DISPATCH,
    EV_MAIN_DIRT_CLEARED,
    EV_REPORT,
    EV_SKIP,
    FAIL,
    METRICS_LOG,
    MODEL_SONNET,
    NO_FIX_ASK,
    NOT_GREEN_SKIP_NOTES,
    PASS,
    PREREVIEW_SKIP_ASK,
    REVIEW_EXTRA_ROUNDS,
    SKIPPED,
    VERIFY_WHY,
    WORK_DIR,
    project,
)
from .configuration.status_marks import MARK_ESCALATE_REASON, MARK_NO_FIX, MARK_PLAN_GAP
from .configuration.step_texts import PLAN_FIX_CHECK_WHY, PLAN_FIXED_NOTE, SCRIPT_CRASH_REASON
from .e1 import is_missing_harness, plan_gap
from .event_cause import extra_round, is_unclear, script_ids
from .event_links import reviewer_before
from .report_marks import marks
from .run import Run
from .steps_dispatch import (
    as_extra_round,
    capped,
    disp_reviewer,
    dispatch_task,
    lead_retry_prefix,
    plan_fix,
    prereview_skip,
    reviews_file,
    step_limit,
    tries_used_up,
)
from .steps_env import GATES_KIND, TEST_KIND, env_repair, env_repair_kind
from .steps_gate import run_gate
from .steps_history import (
    TaskState,
    failed_review_reports,
    hint,
    plan_fault,
)
from .steps_phase import (
    is_webtest,
    next_webtest,
)
from .steps_research import is_research, never_reported, next_research
from .steps_review import (
    after_gate,
    after_reviewer,
    nits_ask,
    review_script,
    run_test_script,
    scope_or_review,
    taskgates_script,
    to_review,
)
from .steps_verify import blocked_for_checks
from .util import append_event, append_jsonl, now, paths, read_text, work_path, write_text
from .worktree_repair import repair_mode_changes
from .worktrees import job_diff


def _after_dev(a, task, mine, rid, s, last):
    if last["verdict"] == DONE:
        repair_mode_changes(os.path.abspath(getattr(a, "dir", ".")), a.stage, task["id"])  # before the Test lines and the review see the modes
        if testrun_on(a):  # the task's Test lines run by script after every dev DONE: the dev only edits
            return run_test_script(a, task, rid)
        return steps_review.quality_or_review(a, task, mine, rid, s)
    return _after_dev_other(a, task, mine, rid, s, last)


def _no_fix(last):
    """-> the dev's reason when its BLOCKED or ESCALATE report carries the `NO FIX:` marker, else None."""
    why = marks(last)[MARK_NO_FIX] if last["verdict"] in (BLOCKED, ESCALATE) else ""
    return why or None


def _test_run(a, tid):
    """The task's Test lines run in its job worktree -> (verdict, note). Lazy import: testrun imports wt, which imports this package."""
    import testrun

    return testrun.run(a.stage, tid, os.path.abspath(getattr(a, "dir", ".")))


def _evidence_green(a, task, last):
    """True when the dev's unclear BLOCKED left a commit and its Test lines run green: the reviewer judges the commit, no synthetic DONE is written."""
    if last["verdict"] != BLOCKED or not is_unclear(last) or not job_diff(a, task["id"]):
        return False
    v, note = _test_run(a, task["id"])
    return v == DONE and not any(n in note for n in NOT_GREEN_SKIP_NOTES)


def _dev_stop(a, task, mine, rid, s, last):
    """The dev verdicts that stop before the checks: no fix, an ESCALATE rerun, a plan gap (its plan fix),
    a BLOCKED on a reviewer finding with no change. None for the rest."""
    if (
        why := _no_fix(last)
    ) is not None:  # no ladder, no retry: the owner decides once (wait for upstream, accept the risk with `orch.py skip`, or change the brief)
        return {
            "action": "ask_main",
            "message": f"{task['id']}: {NO_FIX_ASK}: {why}; report {last['file']}. No further tries run. "
            "Decide: wait for the cause to be fixed (then `orch.py retry`), accept the risk (`orch.py skip`), or change the brief." + hint(a, task["id"]),
        }
    if plan_gap(last):  # no dev of any model can fix the plan: the architect does, once, then the dev runs again (_after_plan_fix)
        gap = _gap_text(last)
        return plan_fix(a, task, mine, rid, last, f"PLAN GAP again after the architect fix: {gap}; report {last['file']}", gap)
    if last["verdict"] == ESCALATE and not (s.sonnet_dev or s.dev_esc > 1):
        # E1(b) and E4: the first dev ESCALATE with its reason moves the step to Sonnet once (e1.model_for); a missing harness stays on Haiku; a second one blocks to the lead below
        return dispatch_task(a, task, rid, "dev", rework=last["file"], mine=mine)
    if is_missing_harness(last):  # still missing after the Haiku retry: the lead adds it to the plan
        return {
            "action": "ask_main",
            "message": f"{task['id']}: PLAN GAP: {_gap_text(last)}; report {last['file']}" + hint(a, task["id"]),
        }
    rev = _reviewer_before(a, mine, last)
    if last["verdict"] == BLOCKED and rev and not job_diff(a, task["id"]):
        # the dev could not act on the reviewer's finding and left no change: another reviewer round would only repeat it
        return {
            "action": "ask_main",
            "message": f"{task['id']}: dev BLOCKED on the reviewer finding with no change ({last.get('reason', '')}); no further review round. "
            f"Decide: the finding {rev['file']} is out of scope (file it in the backlog, then `orch.py skip`) or fix it by hand; report {last['file']}"
            + hint(a, task["id"]),
        }
    return None


def _after_dev_other(a, task, mine, rid, s, last):
    if (stop := _dev_stop(a, task, mine, rid, s, last)) is not None:
        return stop
    if _evidence_green(a, task, last):
        append_jsonl(
            os.path.join(paths(a)[0], METRICS_LOG),
            {"ev": "note", "ts": now(), "stage": a.stage, "task": task["id"], "text": "verdict from evidence: commit + green Test lines"},
        )
        return to_review(a, task, mine, rid)
    if _checks_blocked(a, task, last):  # the checks decide, not the lead: the Test lines and gates run once, green -> review, red -> the lead
        return review_script(task, rid, VERIFY_WHY, steps_verify.command(a, task["id"]))
    return {
        "action": "ask_main",
        "message": f"{task['id']}: dev verdict {last['verdict']} ({last.get('reason', '')}); report {last['file']}" + hint(a, task["id"]),
    }


def _checks_blocked(a, task, last):
    """True when the dev BLOCKED for a tests or environment reason and left a commit (a BLOCKED with no commit still asks the lead)."""
    return last["verdict"] == BLOCKED and blocked_for_checks(last) and bool(job_diff(a, task["id"]))


def _after_verify(a, task, mine, rid, s, last):
    """The verify step after a BLOCKED dev: green -> the review (no ask); red or not run -> the lead (the dev said that it cannot fix it)."""
    if last["verdict"] == DONE:
        return to_review(a, task, mine, rid)
    state = "are red" if last["verdict"] == FAIL else "cannot run"
    return {"action": "ask_main", "message": f"{task['id']}: checks {state} after the dev BLOCKED; output {last['file']}" + hint(a, task["id"])}


def _gap_text(last):
    got = marks(last)
    return (got[MARK_PLAN_GAP]["text"] if got[MARK_PLAN_GAP] else got[MARK_ESCALATE_REASON])[:300]


def _reviewer_before(a, mine, dev_report):
    """The reviewer FAIL/ESCALATE report that the dev `dev_report` was sent to rework, else None. Paired by id through event_links over the whole log."""
    return reviewer_before(getattr(a, "orch_events", None) or mine, mine, dev_report)


def _preflight_followup(a, task, mine, rid, last):
    """The pre-review script ran: FAIL -> the dev reworks, a free round (no review round); otherwise on to the scope check or the reviewer."""
    if last["verdict"] == FAIL:
        return dispatch_task(a, task, rid, "dev", rework=last["file"], free=True, mine=mine)
    return scope_or_review(a, task, mine, rid)


def _env_repair_followup(a, task, mine, rid, last):
    """The environment repair ran: the red step (test run or task gates) runs again."""
    if env_repair_kind(mine, last["id"]) == TEST_KIND:
        return run_test_script(a, task, rid)
    return taskgates_script(a, task, rid)


def _script_followup(a, task, mine, rid, s, last):
    """The script steps that name a follow-up (escalation gate, checks after a BLOCKED dev, environment repair). None for the others."""
    if last["id"] in script_ids(mine, CAUSE_PREFLIGHT):
        return _preflight_followup(a, task, mine, rid, last)
    # the gate only guards the step before it: plan that step again without the gate events (`run_gate` then reads the verdict)
    gates = script_ids(mine, CAUSE_ESCALATION_GATE)
    if last["id"] in gates:  # all of them at once: one per recursion level runs into the recursion limit
        return _next_step(a, task, [e for e in mine if e.get("id") not in gates], rid)
    # the check of a corrected task file; the checks after a BLOCKED dev
    for cause, step in ((CAUSE_PLAN_FIX_CHECK, _after_plan_check), (CAUSE_VERIFY, _after_verify)):
        if last["id"] in script_ids(mine, cause):
            return step(a, task, mine, rid, s, last)
    if last["id"] in script_ids(mine, CAUSE_ENV_REPAIR_TEST, CAUSE_ENV_REPAIR_GATES):
        return _env_repair_followup(a, task, mine, rid, last)
    if last["id"] in script_ids(mine, CAUSE_DOCFIX):
        return _docfix_done(a, task, mine, rid, s, last)
    return None


def _after_reviewer(a, task, mine, rid, s, last):
    """The reviewer-report branch (steps_review): the dispatch helper and the extra-round limit come from this module, so a patch here reaches it."""
    return after_reviewer(a, task, mine, rid, s, last, steps_review.ReviewerDeps(dispatch_task, REVIEW_EXTRA_ROUNDS, append_event))


def _docfix_done(a, task, mine, rid, s, last):
    """The docfix script ran: applied -> the reviewer judges the new commit (not a reviewer try); not applied -> the normal review round."""
    if last["verdict"] == DONE:
        d = disp_reviewer(a, task, rid, mine)
        if d["agent"] == "reviewer":
            d["free"] = True
        return d
    rev = next(e for e in reversed(mine) if e["ev"] == EV_REPORT and e["role"] == "reviewer")
    return _after_reviewer(a, task, mine, rid, s, rev)


def _script_crash(a, task, last):
    """The ask for a script step that broke with no verdict (verdicts._crash_line): a pipeline fault, so no dev run. None for a step that answered."""
    if not str(last.get("reason") or "").startswith(SCRIPT_CRASH_REASON):
        return None
    return {
        "action": "ask_main",
        "message": f"{task['id']}: {last['reason']}; no dev run: fix the pipeline tool; output {last['file']}" + hint(a, task["id"], "review"),
    }


def _after_script(a, task, mine, rid, s, last):
    if (crash := _script_crash(a, task, last)) is not None:
        return crash
    followup = _script_followup(a, task, mine, rid, s, last) or after_gate(a, task, mine, rid, last)
    if followup is not None:
        return followup
    if last["id"] in s.test_ids:  # the test run: BLOCKED -> lead; FAIL -> dev ladder like an ESCALATE; DONE -> pre-review / reviewer
        return _after_test(a, task, mine, rid, s, last)
    if last["id"] in s.gate_ids:  # the task gates: BLOCKED -> lead; FAIL -> free dev rounds, one Sonnet dev, then the lead; DONE -> quality run / review
        return _after_taskgates(a, task, mine, rid, s, last)
    if last["id"] in s.qual_ids:  # advisory: FAIL -> one dev round with the findings (Haiku, or Sonnet for an owner-Sonnet task); anything else -> review
        return _advisory_step(a, task, mine, rid, last)
    return _pre_review_step(a, task, mine, rid, last)


def _advisory_step(a, task, mine, rid, last):
    """An advisory step: FAIL -> one dev round with the findings while the dev has tries left; anything else -> the review."""
    if last["verdict"] == FAIL and not tries_used_up(a, mine, "dev"):
        return dispatch_task(a, task, rid, "dev", rework=last["file"], mine=mine)
    return to_review(a, task, mine, rid)


def _pre_review_step(a, task, mine, rid, last):
    """The pre-review: FAIL -> dev reworks with its reason; SKIPPED is no review: the paid reviewer or the lead (setting), never a pass; anything else -> the paid reviewer."""
    if last["verdict"] == SKIPPED and prereview_skip(a) == PREREVIEW_SKIP_ASK:
        return {
            "action": "ask_main",
            "message": f"{task['id']}: local pre-review skipped, no review happened ({last.get('reason', '')}); report {last['file']}" + hint(a, task["id"]),
        }
    if last["verdict"] == FAIL:
        # not a dev try and no escalation: the dev keeps the model it had
        return dispatch_task(a, task, rid, "dev", rework=last["file"], free=True, mine=mine)
    return disp_reviewer(a, task, rid, mine)


def _env_red(a, task, mine, rid, last, kind):
    """A red step whose output names a missing environment piece: the repair once (not a dev try), then the lead. None when the output is no env red."""
    if not env_failure(read_text(last["file"])):
        return None
    rep = env_repair(a, task["id"], rid, kind, getattr(a, "orch_events", None) or mine)
    if rep is not None:
        return rep
    return {"action": "ask_main", "message": f"{task['id']}: environment still red after the repair ({kind}); output {last['file']}" + hint(a, task["id"])}


def _main_dirt_cleared(a, task, mine, last, rerun):
    """A BLOCKED run that named main-checkout dirt: once the main checkout is clean again (maincheck.check empty against the job's baseline) the `rerun` dispatch runs and the log names the clear. None while the dirt stays: the lead decides."""
    if not any(maincheck.dirt(line) for line in read_text(last["file"]).splitlines()):
        return None
    if maincheck.check(getattr(a, "dir", "."), a.stage, task["id"]):
        return None
    if not any(e["ev"] == EV_MAIN_DIRT_CLEARED and e.get("step") == last["id"] for e in mine):  # decide() runs again before the dispatch is logged
        append_event(paths(a)[1], {"ev": EV_MAIN_DIRT_CLEARED, "task": task["id"], "step": last["id"]})
    return rerun


def _after_test(a, task, mine, rid, s, last):
    if last["verdict"] == BLOCKED:
        if (clear := _main_dirt_cleared(a, task, mine, last, run_test_script(a, task, rid))) is not None:
            return clear
        return {"action": "ask_main", "message": f"{task['id']}: Test lines cannot run (infrastructure); output {last['file']}" + hint(a, task["id"])}
    if last["verdict"] == FAIL:
        return _test_fail_step(a, task, mine, rid, s, last)
    return steps_review.quality_or_review(a, task, mine, rid, s)


def _test_fail_step(a, task, mine, rid, s, last):
    """A red test run: an environment repair once; the plan fix for a Test line that names no test; the lead for another STOP class; else the dev ladder."""
    if (env := _env_red(a, task, mine, rid, last, TEST_KIND)) is not None:
        return env
    repo = getattr(a, "dir", ".")
    cls, why = classify_test_run(read_text(last["file"]), os.path.join(repo, WORK_DIR, a.stage), task["id"], repo)
    if cls == PLAN:  # no test that exists or that the task makes
        return plan_fix(a, task, mine, rid, last, f"test run failed after the architect fix, class {cls}: {why}; output {last['file']}", why)
    if cls in STOP:  # no dev retry and no Sonnet can fix a broken environment
        return {"action": "ask_main", "message": f"{task['id']}: test run failed, class {cls}: {why}; output {last['file']}" + hint(a, task["id"])}
    return _test_rework(a, task, mine, rid, s, last)


def _test_rework(a, task, mine, rid, s, last):
    """The dev rework of a red test run with its output; the lead after a red Sonnet; the plan fix where Sonnet would meet a Test line that selects nothing."""
    if s.sonnet_dev and _reworked_a_review(mine):  # the rework of a review broke a test it had green: one free round, then the lead
        return dispatch_task(a, task, rid, "dev", rework=last["file"], free=True, mine=mine)
    if s.sonnet_dev:  # Sonnet tried already: the lead decides
        return {"action": "ask_main", "message": f"{task['id']}: Test lines still red after Sonnet; output {last['file']}" + hint(a, task["id"])}
    d = dispatch_task(a, task, rid, "dev", rework=last["file"], mine=mine)
    if d["model"] == MODEL_SONNET and nothing_selected(read_text(last["file"]), project(getattr(a, "dir", "."))[AFFECTED_EMPTY_EXITS_KEY]):
        why = "a Test line of the task selects no test, also after the dev reworked it"  # a stronger dev meets the same line
        return plan_fix(a, task, mine, rid, last, f"{why} and the architect fixed it; output {last['file']}", why)
    return d


def _reworked_a_review(mine) -> bool:
    """True when the last dev run answered a reviewer report. Its red gate or test is a fault that run made, not one the dev already failed to fix;
    the round that follows answers the red itself, so there is one such round per review."""
    runs = [i for i, e in enumerate(mine) if e["ev"] == EV_DISPATCH and e.get("role") == "dev"]
    gate_ids = script_ids(mine, CAUSE_ESCALATION_GATE)  # the gate between the review and its rework is no answer
    before = [e for e in mine[: runs[-1]] if e["ev"] == EV_REPORT and e.get("id") not in gate_ids] if runs else []
    return bool(before) and before[-1].get("role") == "reviewer"


def _taskgate_fails(a, task, mine):
    """Red task-gate reports of the task over the whole event log (an auto-retry does not reset the count; a red that a rebase
    dropped is not counted), oldest first."""
    full = [e for e in (getattr(a, "orch_events", None) or mine) if e.get("task") == task["id"]]
    ids = script_ids(full, CAUSE_TASK_GATES) - stale_base.rerun_ids(full)
    return [e for e in full if e["ev"] == EV_REPORT and e["id"] in ids and e["verdict"] == FAIL]


def _taskgates_all(a, task, rid, fails):
    """One rework file with the output of every red gate run, for the Sonnet dev."""
    f = work_path(os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage), f"taskgates-all-{task['id']}-{rid}.md", create=True)
    write_text(f, "".join(f"## gate run {i}\n{read_text(e['file'])}\n" for i, e in enumerate(fails, 1)))
    return f


def _after_taskgates(a, task, mine, rid, s, last):
    if last["verdict"] == BLOCKED:
        if (clear := _main_dirt_cleared(a, task, mine, last, taskgates_script(a, task, rid))) is not None:
            return clear
        return {"action": "ask_main", "message": f"{task['id']}: task gates cannot run; output {last['file']}" + hint(a, task["id"])}
    if last["verdict"] != FAIL:
        return steps_review.quality_or_review(a, task, mine, rid, s)
    return _taskgates_fail_step(a, task, mine, rid, s, last)


def _taskgates_fail_step(a, task, mine, rid, s, last):
    """Red task gates: an environment repair once, free dev rounds, then one Sonnet dev with every red output, then the lead."""
    if (env := _env_red(a, task, mine, rid, last, GATES_KIND)) is not None:
        return env
    fails = _taskgate_fails(a, task, mine)
    if len(fails) <= step_limit(a, "GATE_FREE_ROUNDS"):  # free rounds: no dev try, the dev keeps its model
        return dispatch_task(a, task, rid, "dev", rework=last["file"], free=True, mine=mine)
    if _reworked_a_review(mine):  # a new fault of a review rework, whatever the model: one free round, a second red goes on below
        return dispatch_task(a, task, rid, "dev", rework=last["file"], free=True, mine=mine)
    if s.sonnet_dev:  # red after the Sonnet rework: the lead decides
        return {"action": "ask_main", "message": f"{task['id']}: task gates still red after Sonnet; output {last['file']}" + hint(a, task["id"])}
    return dispatch_task(a, task, rid, "dev", rework=_taskgates_all(a, task, rid, fails), mine=mine)


def _after_plan_fix(a, task, rid, last):
    """The architect ended: the corrected task file is checked before anything runs on it."""
    if last["verdict"] != DONE:
        return {"action": "ask_main", "message": f"{task['id']}: the architect could not fix the plan error; report {last['file']}" + hint(a, task["id"])}
    return review_script(task, rid, PLAN_FIX_CHECK_WHY, plan_fix_check.command(a, task["id"]))


def _after_plan_check(a, task, mine, rid, _s, last):
    """The corrected task file was checked: a problem goes to the lead, else the step that found the fault runs again."""
    if last["verdict"] != DONE:
        return {
            "action": "ask_main",
            "message": f"{task['id']}: the task file is still wrong after the architect fix; output {last['file']}" + hint(a, task["id"]),
        }
    asked = plan_fault(mine)
    if asked and asked["role"] == "reviewer":
        d = disp_reviewer(a, task, rid, mine)
        if d["agent"] == "reviewer":
            d["free"] = True  # the same code is judged against the fixed task file: not a reviewer try
        return d
    if asked and asked["id"] in script_ids(mine, CAUSE_TEST_RUN):  # the work is there: only the Test line was wrong
        return run_test_script(a, task, rid)
    return _dev_again(a, task, mine, rid, asked)


def _dev_again(a, task, mine, rid, asked):
    """The dev run after a plan fix, no dev try: it gets what the run that stopped had to answer, the extra round's file or the last
    failed review. ASKED is the report that named the fault."""
    run = next((e for e in reversed(mine) if e["ev"] == EV_DISPATCH and e["role"] == "dev"), None)
    if run and extra_round(run):  # still the one extra round: same file, same mark in the log
        d = as_extra_round(dispatch_task(a, task, rid, "dev", rework=reviews_file(a, task, run["id"]), free=True, mine=mine))
    else:
        open_reviews = failed_review_reports(mine)
        d = dispatch_task(a, task, rid, "dev", rework=open_reviews[-1]["file"] if open_reviews else None, free=True, mine=mine)
    if asked:
        d["prompt"] += PLAN_FIXED_NOTE.format(report=asked["file"])
    return d


def next_step(a, task, mine, rid) -> dict | None:
    """-> dispatch dict, ask_main dict, or None (task passed) for one task, from its events. Cap: at most MAX_TRIES runs of the dev and of the reviewer
    per task (any model); a fifth one goes to the lead."""
    if r := rebase_fix.action(a, task["id"], rid):  # a retry's rebase conflict: the merger goes before any step of the task
        return r
    return capped(a, task, mine, run_gate(a, task, mine, rid, _next_step(a, task, mine, rid)))


def _next_step(a, task, mine, rid):
    if is_webtest(a, task):
        return next_webtest(a, task, mine, rid)
    if is_research(a, task):
        return next_research(a, task, mine, rid, dispatch_task, run_test_script)
    last = mine[-1] if mine else None
    if last is not None and (act := nits_ask(a, task, last)) is not None:  # before the PASS check: a PASS report whose nits were not stored asks too
        return act
    if any(e["ev"] == EV_SKIP or (e["ev"] == EV_REPORT and e["role"] == "reviewer" and e["verdict"] == PASS) for e in mine):
        return None
    s = TaskState(a, task, mine)
    if last is None:
        prefix = lead_retry_prefix(a, task)  # the lead's retry after a dev ESCALATE: E1(b) reads the events before the marker
        return dispatch_task(a, task, rid, "dev", mine=mine if prefix is None else prefix)
    return _after_last(a, task, mine, rid, s, last)


def _after_last(a, task, mine, rid, s, last):
    """The next step after the task's last event LAST (a dispatch, or a report by role)."""
    if last["ev"] == EV_DISPATCH:
        if last["id"] in Run.of(a).in_flight:  # still running: its report is not late yet
            return {"action": "wait", "message": f"{last['id']} ({last['agent']} on {task['id']}) still running"}
        return never_reported(a, task, last)
    if last.get("role") == ARCHITECT:
        return _after_plan_fix(a, task, rid, last)
    if last.get("role") == "dev":
        return _after_dev(a, task, mine, rid, s, last)
    if last.get("role") == "script":
        return _after_script(a, task, mine, rid, s, last)
    return _after_reviewer(a, task, mine, rid, s, last)  # last was a reviewer report
