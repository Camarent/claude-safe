"""Test phases: the final test, the serve stop, web-test batches, the stage head checks and the test phase list."""

import fnmatch
import os
import re
import shlex

from . import browser_tools, gitx, merged_tests, pr_mode
from .audit_fix_plan import check_fix_step
from .audit_format import stage_work_branch
from .audit_phases import last_report
from .briefs_text import UNVERIFIED_RULE, tail
from .briefs_webtest import head_note, serve_dir, ux_flows_note
from .configuration import (
    BLOCKED,
    DONE,
    EV_DISPATCH,
    FAIL,
    FINAL_GATES_KEY,
    FINAL_TEST_AGAIN_STEP,
    FINAL_TEST_RERUN_STEP,
    FINAL_TEST_STEP,
    FIX_WEB_STEP,
    MERGE_GATES_KEY,
    MODEL_HAIKU,
    PASS,
    SKIPPED,
    STARTED_EVENTS,
    TEST_LINES_STEP,
    WEBTEST_AGAIN_SUFFIX,
    WEBTEST_BATCH,
    WEBTEST_BATCH_SUFFIX,
    WEBTEST_EFFORT,
    WEBTEST_FIX_SUFFIX,
    WEBTEST_MODEL,
    WEBTEST_NO_TOOLS_RE,
    WEBTEST_STEP,
    WEBTEST_WIDTHS,
    WORK_DIR,
    allowed,
    final_gates_on_ci,
    own_browser_tests,
    tool_cmd,
    ui_paths,
)
from .landing_guard import no_fix_round
from .plan_files import task_paths
from .steps_history import history
from .steps_phase import last_verdict, step
from .util import read_text


def env_hint(cfg) -> str:
    """Instruction text for the env vars the project's test commands need ("" when none)."""
    env = cfg.get("test_env") or {}
    return "qrun sets " + " ".join(f"{k}" for k in env) + " itself (no prefix, no export). " if env else ""


def _final_test_step(a, cfg, ids, sid, ok_s, ok_t, gates_only=False):
    """The final verification of a stage or phase: a script when the project has gates or leaves the final gates to CI
    (the script then reads CI), else the tester. GATES_ONLY: the script leaves the Test lines of the merged tasks to test_lines_steps."""
    stage = a.stage
    on_ci = final_gates_on_ci(cfg) and pr_mode.pr_active(a)
    if on_ci or cfg.get("gates") or cfg.get(MERGE_GATES_KEY) or cfg.get(FINAL_GATES_KEY):
        cmd = f"{tool_cmd('audit/final_check.py')} --dir {shlex.quote(a.dir)} --stage {stage}" + (
            f" --ci {shlex.quote(pr_mode.sweep_name(a))}" if on_ci else ""
        )
        cmd += " --gates-only" if gates_only else ""
        return step(
            sid,
            "script",
            None,
            cmd,
            ok_s,
            None,
            "final verification by script, no model: "
            + ("the CI of the pushed branch, or the gates here when CI gives no answer" if on_ci else "gates and per-path checks from pipeline.json"),
        )
    return step(
        sid,
        "tester",
        MODEL_HAIKU,
        f"Stage {stage}: verify the merged result on branch `{stage_work_branch(a, cfg)}` (tasks {ids}): the full test suite, linters and build via qrun, and the `Done:` criteria of each of these tasks (.work/{stage}/task-N.md), no item cap. {env_hint(cfg)}"
        + tail(a, "{rid}", allowed(PASS, FAIL)),
        ok_t,
    )


def serve_stop_step(a, sid):
    """Script safety net after a web-tester step: stop the dev servers it started (the TTL ends them anyway)."""
    return step(
        sid,
        "script",
        None,
        f"{tool_cmd('servectl.py')} stop --state-dir {shlex.quote(serve_dir(a))}",
        {DONE, FAIL},
        None,
        "stop any dev server the web-tester left running (servectl; the TTL is the second net)",
    )


def _web_test_step(a, cfg, ids, sid, ok, prev=""):
    """One browser check of the UI tasks IDS (a batch): every `Done:` criterion of each task, the project flows, both widths and themes. PREV: the report of the earlier run of this batch; a re-check then verifies only its FAIL and UNVERIFIED items."""
    stage = a.stage
    return step(
        sid,
        "web-tester",
        WEBTEST_MODEL,
        f"Stage {stage}: browser-check the UI changed by tasks {ids} on branch `{stage_work_branch(a, cfg)}`: every criterion of the `Done:` of each of these tasks (.work/{stage}/task-N.md), no item cap (this step holds at most {WEBTEST_BATCH} tasks)."
        f" UI paths (globs): {', '.join(ui_paths(cfg))}."
        f" Serve only with servectl and this state dir: `--state-dir {shlex.quote(serve_dir(a))}`."
        + ux_flows_note(a, cfg)
        + head_note(a)
        + f" Check {WEBTEST_WIDTHS} in light and dark, include one wrong-input path and the end state of a flow (a session's finish screen) when a task changes it; read console and network messages."
        + (
            f" Re-check: the fix tasks ran; verify only the FAIL and UNVERIFIED items of the earlier report {prev} and say PASS or FAIL per item."
            if prev
            else ""
        )
        + UNVERIFIED_RULE
        + tail(a, "{rid}", allowed(PASS, FAIL, BLOCKED)),
        ok,
        WEBTEST_EFFORT,
    )


def _ui_batches(a, cfg, tasks, fallback=True):
    """-> the task ids of TASKS in batches of WEBTEST_BATCH: the tasks whose Predicted paths match `ui_paths` (all of them when none does and FALLBACK, as a path may sit in a nested repo)."""
    d = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage)
    globs = ui_paths(cfg)
    hit = [t["id"] for t in tasks if any(fnmatch.fnmatch(p, g) or fnmatch.fnmatch(os.path.basename(p), g) for p in task_paths(d, t["id"]) for g in globs)]
    ids = hit or ([t["id"] for t in tasks] if fallback else [])
    return [ids[i : i + WEBTEST_BATCH] for i in range(0, len(ids), WEBTEST_BATCH)]


def _web_test_id(k, again=False, fix=False):
    """-> the step id of batch K (0-based): the first batch keeps WEBTEST_STEP; FIX batches (the tasks the fix round added) are numbered apart."""
    suffix = f"{WEBTEST_FIX_SUFFIX}{k + 1}" if fix else (f"{WEBTEST_BATCH_SUFFIX}{k + 1}" if k else "")
    return WEBTEST_STEP + suffix + (WEBTEST_AGAIN_SUFFIX if again else "")


def _split_fix_tasks(evs, tasks):
    """-> (the tasks that existed when the fix round started, the tasks it added). Before that round, or when no task has a start event, every task is original: the batch layout never shifts under a finished check."""
    fix = [e for e in history(evs, FIX_WEB_STEP) if e["ev"] == EV_DISPATCH]
    if not fix:
        return tasks, []
    before = _started_before(evs, fix[0]["t"])
    orig = [t for t in tasks if t["id"] in before]
    return (orig, [t for t in tasks if t["id"] not in before]) if orig else (tasks, [])


def _started_before(evs, t) -> set:
    """The ids of the tasks with a start event before time T."""
    return {e["task"] for e in evs if e.get("ev") in STARTED_EVENTS and e.get("task") and e.get("t", 0) < t}


_NO_TOOLS = "no browser tools in headless sessions"


def _no_session_reason(cfg) -> str:
    """-> why no web-tester session starts, "" when one does: it would be a second look at a UI that the project tests itself, or could only BLOCK."""
    if own_browser_tests(cfg):
        return "the project's own checks test the UI in a browser"
    return _NO_TOOLS if browser_tools.missing() else ""


def _webskip_step(a, ids, sid=WEBTEST_STEP, why=_NO_TOOLS):
    """The script step that records the browser check as skipped (UNVERIFIED-WEB) for the task IDS (a list), for the reason WHY."""
    return step(
        sid,
        "script",
        None,
        f"{tool_cmd('ops_steps.py')} webskip --dir {shlex.quote(os.path.abspath(a.dir))} --stage {a.stage} --ids {shlex.quote(', '.join(ids))}",
        {SKIPPED},
        None,
        f"{why}: the browser check is recorded as skipped (UNVERIFIED-WEB), not run",
    )


def _no_browser_tools(report) -> bool:
    """True when the browser-check REPORT (a path, "" = none) says the check could not run: no browser tools (WEBTEST_NO_TOOLS_RE)."""
    return bool(re.search(WEBTEST_NO_TOOLS_RE, read_text(report), re.IGNORECASE))


def _red_batches(a, evs, count) -> tuple[list[int], list[tuple[str, str]]]:
    """-> (the numbers of the COUNT batches to look at again, the step and report of each that FAILED): none of them when the stage landed, because nothing is
    fixed then."""
    bad = [k for k in range(count) if last_verdict(evs, _web_test_id(k)) in (FAIL, BLOCKED)]
    failed = [(sid, last_report(evs, sid)) for k in bad if last_verdict(evs, sid := _web_test_id(k)) == FAIL]
    return ([], []) if failed and no_fix_round(a, evs, FIX_WEB_STEP) else (bad, failed)


def _web_test_phases(a, cfg, tasks, evs):
    """Browser check in batches, then one fix round for the FAILs, one re-check of every batch that failed or stayed unverified, and a check of the tasks the fix round added."""
    if why := _no_session_reason(cfg):  # record the skip visibly (UNVERIFIED-WEB)
        yield [_webskip_step(a, [i for b in _ui_batches(a, cfg, tasks) for i in b], why=why)]
        return
    orig, added = _split_fix_tasks(evs, tasks)
    batches = _ui_batches(a, cfg, orig)
    for k, ids in enumerate(batches):
        yield [_web_test_step(a, cfg, ", ".join(ids), _web_test_id(k), {PASS, FAIL, BLOCKED})]
    bad, failed = _red_batches(a, evs, len(batches))
    if failed:
        yield [check_fix_step(a, cfg, FIX_WEB_STEP, failed, "the browser check failed.", f"{WEBTEST_STEP} FAILED")]
    for k in bad:
        report = last_report(evs, _web_test_id(k))
        if last_verdict(evs, _web_test_id(k)) == BLOCKED and _no_browser_tools(report):
            yield [_webskip_step(a, batches[k], _web_test_id(k, True))]
            continue
        yield [_web_test_step(a, cfg, ", ".join(batches[k]), _web_test_id(k, True), {PASS}, prev=report)]
    for k, ids in enumerate(_ui_batches(a, cfg, added, fallback=False) if added else []):
        yield [_web_test_step(a, cfg, ", ".join(ids), _web_test_id(k, fix=True), {PASS})]
    yield [serve_stop_step(a, f"{WEBTEST_STEP}-stop")]


def _stage_head(a, cfg):
    """-> the commit the stage's work branch points at, "" when git cannot say."""
    try:
        return gitx.out(a.dir, "rev-parse", stage_work_branch(a, cfg))
    except (RuntimeError, OSError):
        return ""


def _with_head(a, cfg, st):
    """STEP with the stage head it is about to run on (logged on its dispatch event)."""
    return {**st, "head": _stage_head(a, cfg)}


def _recorded_head(evs, sid) -> str:
    """The stage head the first dispatch of step SID recorded ('' when none)."""
    return next((e["head"] for e in history(evs, sid) if e["ev"] == EV_DISPATCH and e.get("head")), "")


def _head_moved(a, cfg, evs, sid):
    """True when the dispatch of step SID recorded a stage head and the branch is on another commit now."""
    rec = _recorded_head(evs, sid)
    return bool(rec) and bool(_stage_head(a, cfg)) and rec != _stage_head(a, cfg)


def _ran_on_current_head(a, cfg, evs, sid) -> bool:
    """True when step SID was dispatched on the stage head the branch is on now."""
    rec = _recorded_head(evs, sid)
    return bool(rec) and rec == _stage_head(a, cfg)


def _lines_run_late(a, cfg) -> bool:
    """True when merges ran only a part of the merged tasks' Test lines, so test_lines_steps has to run them all before the stage lands."""
    return bool(cfg.get("worktrees")) and merged_tests.final_script_follows(a.dir, a.stage, cfg)


def test_lines_steps(a, cfg, evs, suffix=""):
    """The Test lines of every merged task before the stage lands, for the tasks merged since the final test (a script that runs nothing when nothing but
    the version bump changed since they were all green). A red one gets one fix round and must then be green. SUFFIX tells a later place of the
    step from the first."""
    if not _lines_run_late(a, cfg):
        return
    sid = TEST_LINES_STEP + suffix
    cmd = f"{tool_cmd('audit/final_check.py')} --dir {shlex.quote(a.dir)} --stage {a.stage} --lines-only"
    why = "before landing: the Test lines of every merged task, when a commit came after their last green run"
    yield [step(sid, "script", None, cmd, {DONE, FAIL}, None, why)]
    if last_verdict(evs, sid) == FAIL and not no_fix_round(a, evs, f"fix-plan-{sid}"):
        what = "the Test lines of merged tasks are red on the stage branch."
        yield [check_fix_step(a, cfg, f"fix-plan-{sid}", [(sid, last_report(evs, sid))], what, f"{sid} FAILED")]
        yield [step(f"{sid}-2", "script", None, cmd, {DONE}, None, why)]


# noassert: a phase generator named for the test phase, not a test; its callers assert on the steps it yields
def test_phases(a, cfg, flags, tasks, evs):
    """Final verification, each with one bounded fix round when it comes back FAIL. final_check.py has rerun each red gate once by then; final-test-2 must come back DONE."""
    ids = ", ".join(t["id"] for t in tasks)
    yield [
        _with_head(a, cfg, _final_test_step(a, cfg, ids, FINAL_TEST_STEP, {DONE, FAIL}, {PASS, FAIL}))
    ]  # a red result is not a stop: one bounded fix round first, then the lead
    latest = FINAL_TEST_STEP
    if last_verdict(evs, latest) == "FAIL" and _head_moved(a, cfg, evs, latest):  # the report is old: judge the code as it is now before planning fixes
        latest = FINAL_TEST_RERUN_STEP
        yield [_with_head(a, cfg, _final_test_step(a, cfg, ids, latest, {DONE, FAIL}, {PASS, FAIL}))]
    if latest == FINAL_TEST_RERUN_STEP and last_verdict(evs, latest) is not None and not _ran_on_current_head(a, cfg, evs, latest):
        latest = FINAL_TEST_STEP  # a rerun on an older head says nothing about the code now: the failed run decides again
    if last_verdict(evs, latest) == "FAIL" and not no_fix_round(a, evs, "fix-plan-test"):
        yield [
            check_fix_step(
                a,
                cfg,
                "fix-plan-test",
                [(latest, last_report(evs, latest))],
                "the final verification (full test suite and checks) failed.",
                f"{FINAL_TEST_STEP} FAILED",
            )
        ]
        again = _final_test_step(a, cfg, ids, FINAL_TEST_AGAIN_STEP, {DONE}, {PASS}, gates_only=_lines_run_late(a, cfg))
        yield [_with_head(a, cfg, again)]  # after the fix tasks have run
    if flags["ui"]:  # after final-test: the browser check needs the rebuilt WASM, and a failed suite makes it pointless
        yield from _web_test_phases(a, cfg, tasks, evs)
