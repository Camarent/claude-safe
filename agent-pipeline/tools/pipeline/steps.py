"""Per-task state machine (dev -> reviewer rounds), step dicts and the parallel-phase runner."""

import os
import re

from . import maincheck
from .briefs import ENV_DRY_NO_CCN as ENV_DRY_NO_CCN
from .briefs import last_report_file as last_report_file
from .briefs import plan_fix_prompt as plan_fix_prompt
from .briefs import prompt_for as prompt_for
from .briefs import qualityrun_on as qualityrun_on
from .briefs import research_prompt as research_prompt
from .briefs import testrun_on
from .briefs import webtest_prompt as webtest_prompt
from .classify import STOP, classify_test_run, env_failure
from .configuration import (
    ARCHITECT,
    BLOCKED,
    DONE,
    ESCALATE,
    EV_DISPATCH,
    EV_MAIN_DIRT_CLEARED,
    EV_REPORT,
    EV_SKIP,
    FAIL,
    GATE_FREE_ROUNDS,
    MAX_TRIES,
    METRICS_LOG,
    PASS,
    PREREVIEW_SKIP_ASK,
    REVIEW_EXTRA_ROUNDS,
    SKIPPED,
    WORK_DIR,
)
from .configuration import DIFF_SHA_LEN as DIFF_SHA_LEN
from .configuration import ENV_PREREVIEW_SKIP as ENV_PREREVIEW_SKIP
from .configuration import EV_RETRY as EV_RETRY
from .configuration import EXTRA_ROUND_WHY as EXTRA_ROUND_WHY
from .configuration import GATE_PLAN_ERROR as GATE_PLAN_ERROR
from .configuration import MAX_ROUNDS as MAX_ROUNDS
from .configuration import MODEL_SONNET as MODEL_SONNET
from .configuration import PHASES_DIR as PHASES_DIR
from .configuration import PLAN_ERROR as PLAN_ERROR
from .configuration import PLAN_NOTES_FILE as PLAN_NOTES_FILE
from .configuration import PREREVIEW_DIFF_CHARS as PREREVIEW_DIFF_CHARS
from .configuration import PREREVIEW_FREE_ROUNDS as PREREVIEW_FREE_ROUNDS
from .configuration import PREREVIEW_SKIP_REVIEWER as PREREVIEW_SKIP_REVIEWER
from .configuration import RULES_FILE as RULES_FILE
from .configuration import (
    SCOUT as SCOUT,
)
from .configuration import WEB_TESTER as WEB_TESTER
from .configuration import driver_gates_on as driver_gates_on
from .configuration import gates_of as gates_of
from .configuration import project as project
from .configuration import repo_dir as repo_dir
from .configuration import tool_cmd as tool_cmd
from .e1 import is_missing_harness as is_missing_harness
from .e1 import model_for as model_for
from .plan_files import paths_in as paths_in
from .plan_files import task_type_of as task_type_of
from .report_preflight import PREFLIGHT_WHY
from .stagedir import resolve_stage as resolve_stage
from .steps_dispatch import _dirty_rework as _dirty_rework
from .steps_dispatch import _disp as _disp
from .steps_dispatch import _disp_reviewer as _disp_reviewer
from .steps_dispatch import _dispatch_head as _dispatch_head
from .steps_dispatch import _is_lead_retry as _is_lead_retry
from .steps_dispatch import _last_report_is_dev_escalate as _last_report_is_dev_escalate
from .steps_dispatch import _lead_retry_prefix as _lead_retry_prefix
from .steps_dispatch import _no_commit_ask as _no_commit_ask
from .steps_dispatch import _same_head_fail as _same_head_fail
from .steps_dispatch import _task_type as _task_type
from .steps_dispatch import _tries as _tries
from .steps_dispatch import capped as capped
from .steps_dispatch import gate_on as gate_on
from .steps_dispatch import is_report as is_report
from .steps_dispatch import prereview_on as prereview_on
from .steps_dispatch import prereview_skip as prereview_skip
from .steps_dispatch import task_gates_on as task_gates_on
from .steps_docfix import DOCFIX_WHY
from .steps_docfix import repeated_pair as repeated_pair
from .steps_env import ENV_REPAIR_WHY, GATES_KIND, TEST_KIND, env_repair, env_repair_kind
from .steps_fields import (
    escalate_reason as escalate_reason,
)  # moved names, re-exported for driver.py and the tests of pipeline.steps
from .steps_fields import (
    task_type_field as task_type_field,
)
from .steps_gate import GATE_FAILURES as GATE_FAILURES
from .steps_gate import GATE_VERDICT_RE as GATE_VERDICT_RE
from .steps_gate import PLAN_GAP_RE as PLAN_GAP_RE
from .steps_gate import _after_task_gates_red as _after_task_gates_red
from .steps_gate import _events_after as _events_after
from .steps_gate import _gate as _gate
from .steps_gate import _gate_after_failure as _gate_after_failure
from .steps_gate import _gate_files as _gate_files
from .steps_gate import _gate_script as _gate_script
from .steps_gate import _gate_veto as _gate_veto
from .steps_gate import _judge_applies as _judge_applies
from .steps_gate import _no_edit_first_run as _no_edit_first_run
from .steps_gate import _paid_dev_retry as _paid_dev_retry
from .steps_gate import _plan_gap as _plan_gap
from .steps_gate import straight_to_sonnet as straight_to_sonnet
from .steps_history import (  # moved names, re-exported here (`X as X`) for the callers of pipeline.steps
    PLAN_ERROR_RE as PLAN_ERROR_RE,
)
from .steps_history import (
    _after_retry as _after_retry,
)
from .steps_history import (
    _extra_rounds_ran as _extra_rounds_ran,
)
from .steps_history import (
    _failed_review_reports as _failed_review_reports,
)
from .steps_history import (
    _failed_rounds as _failed_rounds,
)
from .steps_history import (
    _is_report as _is_report,
)
from .steps_history import (
    _plan_error as _plan_error,
)
from .steps_history import (
    _reports as _reports,
)
from .steps_history import (
    _reviewer_reports as _reviewer_reports,
)
from .steps_history import (
    _TaskState,
    hint,
    script_ids,
)
from .steps_history import failed_event as failed_event
from .steps_history import failing_reports as failing_reports
from .steps_history import history as history
from .steps_history import (
    sonnet_dev_dispatched as sonnet_dev_dispatched,
)
from .steps_phase import ALWAYS_SCRIPT as ALWAYS_SCRIPT
from .steps_phase import _branch_head as _branch_head
from .steps_phase import _next_webtest as _next_webtest
from .steps_phase import _phase_dispatch as _phase_dispatch
from .steps_phase import _phase_failed_ask as _phase_failed_ask
from .steps_phase import _phase_passed as _phase_passed
from .steps_phase import _phase_step as _phase_step
from .steps_phase import _stale_web_report as _stale_web_report
from .steps_phase import is_webtest as is_webtest
from .steps_phase import last_verdict as last_verdict
from .steps_phase import ops_as_script as ops_as_script
from .steps_phase import run_phase as run_phase
from .steps_phase import step as step
from .steps_research import (
    _never_reported as _never_reported,
)

# moved names, re-exported here (`X as X`) for the callers of pipeline.steps
from .steps_research import (
    _next_research as _next_research,
)
from .steps_research import (
    _research_after_apply as _research_after_apply,
)
from .steps_research import (
    _research_after_scout as _research_after_scout,
)
from .steps_research import (
    _research_ask as _research_ask,
)
from .steps_research import (
    _research_start as _research_start,
)
from .steps_research import (
    is_research as is_research,
)
from .steps_review import DIFF_SHA_RE as DIFF_SHA_RE
from .steps_review import GATES_LINE as GATES_LINE
from .steps_review import _after_gate as _after_gate

# moved names, re-exported here (`X as X`) for the callers of pipeline.steps
from .steps_review import (
    _after_reviewer as _review_branch,
)
from .steps_review import (
    _docfix_dispatch as _docfix_dispatch,
)
from .steps_review import (
    _extra_round as _extra_round,
)
from .steps_review import _files_unchanged as _files_unchanged
from .steps_review import _gates_rework as _gates_rework
from .steps_review import (
    _plan_fix as _plan_fix,
)
from .steps_review import _pre_review_diff as _pre_review_diff
from .steps_review import _preflight_script as _preflight_script
from .steps_review import _prereview_done as _prereview_done
from .steps_review import _prereview_or_review as _prereview_or_review
from .steps_review import _quality_or_review as _quality_or_review
from .steps_review import _scope_or_review as _scope_or_review
from .steps_review import (
    _script as _script,
)
from .steps_review import _script_fails as _script_fails
from .steps_review import _taskgates_script as _taskgates_script
from .steps_review import _test_run_script as _test_run_script
from .steps_review import _to_review as _to_review
from .steps_verify import VERIFY_WHY, blocked_for_checks
from .steps_verify import command as verify_command
from .util import append_event, append_jsonl, now, paths, read_text, work_path, write_text
from .verdicts import is_unclear
from .worktree_repair import repair_mode_changes
from .worktrees import deliverable_texts as deliverable_texts
from .worktrees import files_sha as files_sha
from .worktrees import job_diff
from .worktrees import job_dirty as job_dirty
from .worktrees import job_heads as job_heads
from .worktrees import uncommitted_diff as uncommitted_diff


def _after_dev(a, task, mine, rid, s, last):
    if last["verdict"] == DONE:
        repair_mode_changes(os.path.abspath(getattr(a, "dir", ".")), a.stage, task["id"])  # before the Test lines and the review see the modes
        if testrun_on(a) and len(s.test_ids) < s.dev_done:  # the task's Test lines run by script after every dev DONE: the dev only edits
            return _test_run_script(a, task, rid)
        return _quality_or_review(a, task, mine, rid, s)
    return _after_dev_other(a, task, mine, rid, s, last)


NO_FIX_RE = re.compile(
    r"^\s*(?:VERDICT:\s*)?(?:BLOCKED|ESCALATE): NO FIX ?[:\-\u2013\u2014]\s*(.*)$", re.MULTILINE
)  # a dev report line: no model can fix this by editing (the cause is outside the repo, e.g. an upstream package with no fixed version)


def _no_fix(last):
    """-> the dev's reason when its BLOCKED or ESCALATE report carries the `NO FIX:` marker, else None."""
    m = NO_FIX_RE.search(read_text(last["file"])) if last["verdict"] in (BLOCKED, ESCALATE) else None
    return (m.group(1)[:300] or "no reason given") if m else None


def _test_run(a, tid):
    """The task's Test lines run in its job worktree -> (verdict, note). Lazy import: testrun imports wt, which imports this package."""
    import testrun

    return testrun.run(a.stage, tid, os.path.abspath(getattr(a, "dir", ".")))


def _evidence_green(a, task, last):
    """True when the dev's unclear BLOCKED left a commit and its Test lines run green: the reviewer judges the commit, no synthetic DONE is written."""
    if last["verdict"] != BLOCKED or not is_unclear(last.get("reason")) or not job_diff(a, task["id"]):
        return False
    v, note = _test_run(a, task["id"])
    return v == DONE and "skipped" not in note


def _after_dev_other(a, task, mine, rid, s, last):
    if (
        why := _no_fix(last)
    ) is not None:  # no ladder, no retry: the owner decides once (wait for upstream, accept the risk with `orch.py skip`, or change the brief)
        return {
            "action": "ask_main",
            "message": f"{task['id']}: NO FIX, owner decision: {why}; report {last['file']}. No further tries run. "
            "Decide: wait for the cause to be fixed (then `orch.py retry`), accept the risk (`orch.py skip`), or change the brief." + hint(a, task["id"]),
        }
    if last["verdict"] == ESCALATE and not (s.sonnet_dev or s.dev_esc > 1):
        # E1(b) and E4: the first dev ESCALATE with its reason moves the step to Sonnet once (e1.model_for); a missing harness stays on Haiku; a second one blocks to the lead below
        return _disp(a, task, rid, "dev", rework=last["file"], mine=mine)
    # a missing harness on the Haiku retry is a plan gap too (is_missing_harness)
    if _plan_gap(last) or is_missing_harness(last):  # Sonnet (or an owner-Sonnet task) also found a plan gap: the lead fixes the plan
        return {
            "action": "ask_main",
            "message": f"{task['id']}: PLAN GAP: {_gap_text(last)}; report {last['file']}" + hint(a, task["id"]),
        }
    rev = _reviewer_before(mine, last)
    if last["verdict"] == BLOCKED and rev and not job_diff(a, task["id"]):
        # the dev could not act on the reviewer's finding and left no change: another reviewer round would only repeat it
        return {
            "action": "ask_main",
            "message": f"{task['id']}: dev BLOCKED on the reviewer finding with no change ({last.get('reason', '')}); no further review round. "
            f"Decide: the finding {rev['file']} is out of scope (file it in the backlog, then `orch.py skip`) or fix it by hand; report {last['file']}"
            + hint(a, task["id"]),
        }
    if _evidence_green(a, task, last):
        append_jsonl(
            os.path.join(paths(a)[0], METRICS_LOG),
            {"ev": "note", "ts": now(), "stage": a.stage, "task": task["id"], "text": "verdict from evidence: commit + green Test lines"},
        )
        return _to_review(a, task, mine, rid)
    if _checks_blocked(a, task, last):  # the checks decide, not the lead: the Test lines and gates run once, green -> review, red -> dev
        return _script(task, rid, VERIFY_WHY, verify_command(a, task["id"]))
    return {
        "action": "ask_main",
        "message": f"{task['id']}: dev verdict {last['verdict']} ({last.get('reason', '')}); report {last['file']}" + hint(a, task["id"]),
    }


def _checks_blocked(a, task, last):
    """True when the dev BLOCKED for a tests or environment reason and left a commit (a BLOCKED with no commit still asks the lead)."""
    return last["verdict"] == BLOCKED and blocked_for_checks(last) and bool(job_diff(a, task["id"]))


def _after_verify(a, task, mine, rid, s, last):
    """The verify step after a BLOCKED dev: green -> the review (no ask); red -> the dev reworks with the output; anything else -> the lead."""
    if last["verdict"] == DONE:
        return _to_review(a, task, mine, rid)
    if last["verdict"] == FAIL:
        return _disp(a, task, rid, "dev", rework=last["file"], mine=mine)
    return {"action": "ask_main", "message": f"{task['id']}: checks cannot run after the dev BLOCKED; output {last['file']}" + hint(a, task["id"])}


def _gap_text(last):
    m = re.search(r"^\s*(?:VERDICT:\s*)?ESCALATE: PLAN GAP ?[:\-\u2013\u2014]\s*(.*)$", read_text(last["file"]), re.MULTILINE)
    return (m.group(1) if m else escalate_reason(read_text(last["file"])))[:300]


def _reviewer_before(mine, dev_report):
    """The reviewer FAIL/ESCALATE report that the dev `dev_report` was sent to rework, else None."""
    i = next((k for k, e in enumerate(mine) if e is dev_report), 0)
    rep = next((e for e in reversed(mine[:i]) if e["ev"] == EV_REPORT and e.get("role") == "reviewer"), None)
    return rep if rep and rep["verdict"] in (FAIL, ESCALATE) else None


def _script_followup(a, task, mine, rid, s, last):
    """The script steps that name a follow-up (escalation gate, checks after a BLOCKED dev, environment repair). None for the others."""
    if last["id"] in script_ids(
        mine, PREFLIGHT_WHY
    ):  # FAIL -> the dev reworks, a free round (no review round); otherwise on to the pre-review and the reviewer
        if last["verdict"] == FAIL:
            return _disp(a, task, rid, "dev", rework=last["file"], free=True, mine=mine)
        return _scope_or_review(a, task, mine, rid)
    if last["id"] in script_ids(
        mine, "escalation gate"
    ):  # the gate only guards the step before it: plan that step again without the gate events (`_gate` then reads the verdict)
        return _next_step(a, task, [e for e in mine if e.get("id") != last["id"]], rid)
    if last["id"] in script_ids(mine, VERIFY_WHY):  # the checks after a BLOCKED dev: green -> review, red -> the dev with the output
        return _after_verify(a, task, mine, rid, s, last)
    if last["id"] in script_ids(mine, ENV_REPAIR_WHY):  # the environment repair ran: the red step (test run or task gates) runs again
        if env_repair_kind(mine, last["id"]) == TEST_KIND:
            return _test_run_script(a, task, rid)
        return _taskgates_script(a, task, rid)
    if last["id"] in script_ids(mine, DOCFIX_WHY):
        return _docfix_done(a, task, mine, rid, s, last)
    return None


def _after_reviewer(a, task, mine, rid, s, last):
    """The reviewer-report branch (steps_review): the dispatch helper and the extra-round limit come from this module, so a patch here reaches it."""
    return _review_branch(a, task, mine, rid, s, last, _disp, REVIEW_EXTRA_ROUNDS, append_event)


def _docfix_done(a, task, mine, rid, s, last):
    """The docfix script ran: applied -> the reviewer judges the new commit (not a reviewer try); not applied -> the normal review round."""
    if last["verdict"] == DONE:
        d = _disp_reviewer(a, task, rid, mine)
        if d["agent"] == "reviewer":
            d["free"] = True
        return d
    rev = next(e for e in reversed(mine) if e["ev"] == EV_REPORT and e["role"] == "reviewer")
    return _after_reviewer(a, task, mine, rid, s, rev)


def _after_script(a, task, mine, rid, s, last):
    followup = _script_followup(a, task, mine, rid, s, last) or _after_gate(a, task, mine, rid, last)
    if followup is not None:
        return followup
    if last["id"] in s.test_ids:  # the test run: BLOCKED -> lead; FAIL -> dev ladder like an ESCALATE; DONE -> pre-review / reviewer
        return _after_test(a, task, mine, rid, s, last)
    if last["id"] in s.gate_ids:  # the task gates: BLOCKED -> lead; FAIL -> free dev rounds, one Sonnet dev, then the lead; DONE -> quality run / review
        return _after_taskgates(a, task, mine, rid, s, last)
    if last["id"] in s.qual_ids:  # advisory: FAIL -> one dev round with the findings (Haiku, or Sonnet for an owner-Sonnet task); anything else -> review
        if last["verdict"] == FAIL and _tries(mine, "dev") < MAX_TRIES:
            return _disp(a, task, rid, "dev", rework=last["file"], mine=mine)
        return _to_review(a, task, mine, rid)
    # the pre-review: FAIL -> dev reworks with its reason; SKIPPED is no review: the paid reviewer or the lead (setting), never a pass; anything else -> the paid reviewer
    if last["verdict"] == SKIPPED and prereview_skip(a) == PREREVIEW_SKIP_ASK:
        return {
            "action": "ask_main",
            "message": f"{task['id']}: local pre-review skipped, no review happened ({last.get('reason', '')}); report {last['file']}" + hint(a, task["id"]),
        }
    if last["verdict"] == FAIL:
        # not a dev try and no escalation: the dev keeps the model it had
        return _disp(a, task, rid, "dev", rework=last["file"], free=True, mine=mine)
    return _disp_reviewer(a, task, rid, mine)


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
        if (clear := _main_dirt_cleared(a, task, mine, last, _test_run_script(a, task, rid))) is not None:
            return clear
        return {"action": "ask_main", "message": f"{task['id']}: Test lines cannot run (infrastructure); output {last['file']}" + hint(a, task["id"])}
    if last["verdict"] == FAIL:
        if (env := _env_red(a, task, mine, rid, last, TEST_KIND)) is not None:
            return env
        repo = getattr(a, "dir", ".")
        cls, why = classify_test_run(read_text(last["file"]), os.path.join(repo, WORK_DIR, a.stage), task["id"], repo)
        if cls in STOP:  # no dev retry and no Sonnet can fix a wrong Test line or a broken environment
            return {"action": "ask_main", "message": f"{task['id']}: test run failed, class {cls}: {why}; output {last['file']}" + hint(a, task["id"])}
        if s.sonnet_dev:  # Sonnet tried already: the lead decides
            return {"action": "ask_main", "message": f"{task['id']}: Test lines still red after Sonnet; output {last['file']}" + hint(a, task["id"])}
        return _disp(a, task, rid, "dev", rework=last["file"], mine=mine)
    return _quality_or_review(a, task, mine, rid, s)


def _taskgate_fails(a, task, mine):
    """Red task-gate reports of the task over the whole event log (an auto-retry does not reset the count), oldest first."""
    full = [e for e in (getattr(a, "orch_events", None) or mine) if e.get("task") == task["id"]]
    ids = script_ids(full, "task gates")
    return [e for e in full if e["ev"] == EV_REPORT and e["id"] in ids and e["verdict"] == FAIL]


def _taskgates_all(a, task, rid, fails):
    """One rework file with the output of every red gate run, for the Sonnet dev."""
    f = work_path(os.path.join(getattr(a, "dir", "."), WORK_DIR, a.stage), f"taskgates-all-{task['id']}-{rid}.md", create=True)
    write_text(f, "".join(f"## gate run {i}\n{read_text(e['file'])}\n" for i, e in enumerate(fails, 1)))
    return f


def _after_taskgates(a, task, mine, rid, s, last):
    if last["verdict"] == BLOCKED:
        if (clear := _main_dirt_cleared(a, task, mine, last, _taskgates_script(a, task, rid))) is not None:
            return clear
        return {"action": "ask_main", "message": f"{task['id']}: task gates cannot run; output {last['file']}" + hint(a, task["id"])}
    if last["verdict"] != FAIL:
        return _quality_or_review(a, task, mine, rid, s)
    if (env := _env_red(a, task, mine, rid, last, GATES_KIND)) is not None:
        return env
    fails = _taskgate_fails(a, task, mine)
    if len(fails) <= GATE_FREE_ROUNDS:  # free rounds: no dev try, the dev keeps its model
        return _disp(a, task, rid, "dev", rework=last["file"], free=True, mine=mine)
    if s.sonnet_dev:  # red after the Sonnet rework: the lead decides
        return {"action": "ask_main", "message": f"{task['id']}: task gates still red after Sonnet; output {last['file']}" + hint(a, task["id"])}
    return _disp(a, task, rid, "dev", rework=_taskgates_all(a, task, rid, fails), mine=mine)


def _after_plan_fix(a, task, mine, rid, s, last):
    if last["verdict"] != DONE:
        return {"action": "ask_main", "message": f"{task['id']}: the architect could not fix the plan error; report {last['file']}" + hint(a, task["id"])}
    d = _disp_reviewer(a, task, rid, mine)
    if d["agent"] == "reviewer":
        d["free"] = True  # the same code is judged against the fixed task file: not a reviewer try
    return d


def next_step(a, task, mine, rid) -> dict | None:
    """-> dispatch dict, ask_main dict, or None (task passed) for one task, from its events. Cap: at most MAX_TRIES runs of the dev and of the reviewer
    per task (any model); a fifth one goes to the lead."""
    return capped(a, task, mine, _gate(a, task, mine, rid, _next_step(a, task, mine, rid)))


def _next_step(a, task, mine, rid):
    if is_webtest(a, task):
        return _next_webtest(a, task, mine, rid)
    if is_research(a, task):
        return _next_research(a, task, mine, rid, _disp, _test_run_script)
    if any(e["ev"] == EV_SKIP or (e["ev"] == EV_REPORT and e["role"] == "reviewer" and e["verdict"] == PASS) for e in mine):
        return None
    last = mine[-1] if mine else None
    s = _TaskState(a, task, mine)
    if last is None:
        prefix = _lead_retry_prefix(a, task)  # the lead's retry after a dev ESCALATE: E1(b) reads the events before the marker
        return _disp(a, task, rid, "dev", mine=mine if prefix is None else prefix)
    return _after_last(a, task, mine, rid, s, last)


def _after_last(a, task, mine, rid, s, last):
    """The next step after the task's last event LAST (a dispatch, or a report by role)."""
    if last["ev"] == EV_DISPATCH:
        return _never_reported(a, task, last)
    if last.get("role") == ARCHITECT:
        return _after_plan_fix(a, task, mine, rid, s, last)
    if last.get("role") == "dev":
        return _after_dev(a, task, mine, rid, s, last)
    if last.get("role") == "script":
        return _after_script(a, task, mine, rid, s, last)
    return _after_reviewer(a, task, mine, rid, s, last)  # last was a reviewer report
