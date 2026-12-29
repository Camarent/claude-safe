"""Test phases: the final test, the serve stop, web-test batches, the stage head checks and the test phase list."""

import fnmatch
import json
import os
import re
import shlex

from . import gitx
from .audit_format import stage_work_branch
from .audit_phases import (
    fix_step,
    last_report,
)
from .briefs import tail
from .briefs_text import UNVERIFIED_RULE
from .briefs_webtest import head_note, serve_dir, ux_flows_note, webtest_build_note
from .configuration import (
    BLOCKED,
    DONE,
    EV_DISPATCH,
    FAIL,
    FINAL_BASE_RED_RULE,
    FINAL_GATES_KEY,
    FINAL_TEST_RERUN_STEP,
    FINALTEST_TRIAGE_STEP,
    FIX_WEB_STEP,
    MERGE_GATES_KEY,
    MODEL_HAIKU,
    PASS,
    PREFLIGHT_MARKER,
    SKIPPED,
    STARTED_EVENTS,
    TASKS_FILE,
    WEBTEST_AGAIN_SUFFIX,
    WEBTEST_BATCH,
    WEBTEST_BATCH_SUFFIX,
    WEBTEST_EFFORT,
    WEBTEST_FIX_SUFFIX,
    WEBTEST_NO_TOOLS_RE,
    WEBTEST_STEP,
    WEBTEST_WIDTHS,
    WORK_DIR,
    allowed,
    tool_cmd,
    ui_paths,
    webtest_fallback_cmds,
    webtest_listed_tools,
    webtest_model,
    webtest_tools_missing,
)
from .plan_files import task_paths
from .steps_history import history
from .steps_phase import last_verdict, step
from .util import read_text


def env_hint(cfg) -> str:
    """Instruction text for the env vars the project's test commands need ("" when none)."""
    env = cfg.get("test_env") or {}
    return "qrun sets " + " ".join(f"{k}" for k in env) + " itself (no prefix, no export), " if env else ""


def _final_test_step(a, cfg, ids, sid, ok_s, ok_t):
    stage = a.stage
    if cfg.get("gates") or cfg.get(MERGE_GATES_KEY) or cfg.get(FINAL_GATES_KEY):
        cmd = f"{tool_cmd('audit/final_check.py')} --dir {shlex.quote(a.dir)} --stage {stage}"
        base_head = _preflight_head(a)
        if base_head:  # the final check compares a red gate with the base commit (red on base is not the stage's fault)
            cmd += f" --base-head {shlex.quote(base_head)}"
        return step(
            sid,
            "script",
            None,
            cmd,
            ok_s,
            None,
            "final verification by script: gates and per-path checks from pipeline.json, no model",
        )
    return step(
        sid,
        "tester",
        MODEL_HAIKU,
        f"Stage {stage}: verify the merged result on branch `{stage_work_branch(a, cfg)}` (tasks {ids}): the full test suite, linters and build via qrun, and the done criteria in .work/{stage}/{TASKS_FILE}. For node tests: {env_hint(cfg)}pass globs not directories; run python tests as python3 -I <file>. Warning gate (owner 2026-10-28): also run every command listed under `each` in pipeline.json, once per match (qrun); ANY warning is FAIL: name the code and count, the fix goes to the check (if it is wrong) or the content, never an ignore."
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
        webtest_model(cfg),
        f"Stage {stage}: browser-check the UI changed by tasks {ids} on branch `{stage_work_branch(a, cfg)}`: every criterion of the `Done:` of each of these tasks (.work/{stage}/task-N.md), no item cap (this step holds at most {WEBTEST_BATCH} tasks)."
        f" UI paths (globs): {', '.join(ui_paths(cfg))}."
        f" Serve only with servectl and this state dir: `--state-dir {shlex.quote(serve_dir(a))}`."
        + webtest_build_note(cfg)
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


def _webskip_step(a, ids, sid=WEBTEST_STEP):
    """The script step that records the browser check as skipped (UNVERIFIED-WEB) for the task IDS (a list)."""
    return step(
        sid,
        "script",
        None,
        f"{tool_cmd('ops_steps.py')} webskip --dir {shlex.quote(os.path.abspath(a.dir))} --stage {a.stage} --ids {shlex.quote(', '.join(ids))}",
        {SKIPPED},
        None,
        "no browser tools in headless sessions (pipeline.json webtest_tools_available false): the browser check is recorded as skipped (UNVERIFIED-WEB), not run",
    )


def _no_browser_tools(report) -> bool:
    """True when the browser-check REPORT (a path, "" = none) says the check could not run: no browser tools (WEBTEST_NO_TOOLS_RE)."""
    return bool(re.search(WEBTEST_NO_TOOLS_RE, read_text(report), re.IGNORECASE))


def _fallback_steps(cfg, sid):
    """One script step per webtest_fallback_cmd, run in place of a browser check that could not run."""
    for n, cmd in enumerate(webtest_fallback_cmds(cfg), 1):
        yield [step(f"{sid}-fb{n}", "script", None, cmd, {DONE}, None, "fallback for the browser check that could not run (no browser tools)")]


def _no_tools_steps(a, cfg, ids, sid):
    """Steps for a batch whose browser check could not run: the UNVERIFIED-WEB skip for its tasks, then the fallback steps."""
    yield [_webskip_step(a, ids, sid)]
    yield from _fallback_steps(cfg, sid)


def _web_test_phases(a, cfg, tasks, evs):
    """Browser check in batches, then one fix round for the FAILs, one re-check of every batch that failed or stayed unverified, and a check of the tasks the fix round added."""
    # preflight: no browser tools in the session (none listed, or none matching webtest_requires_tools): record the skip visibly (UNVERIFIED-WEB) and run the fallback, do not dispatch a session that can only BLOCK
    if webtest_tools_missing(cfg, webtest_listed_tools(cfg)):
        yield [_webskip_step(a, [i for b in _ui_batches(a, cfg, tasks) for i in b])]
        yield from _fallback_steps(cfg, WEBTEST_STEP)
        return
    orig, added = _split_fix_tasks(evs, tasks)
    batches = _ui_batches(a, cfg, orig)
    for k, ids in enumerate(batches):
        yield [_web_test_step(a, cfg, ", ".join(ids), _web_test_id(k), {PASS, FAIL, BLOCKED})]
    bad = [k for k in range(len(batches)) if last_verdict(evs, _web_test_id(k)) in (FAIL, BLOCKED)]
    failed = [last_report(evs, _web_test_id(k)) for k in bad if last_verdict(evs, _web_test_id(k)) == FAIL]
    if failed:
        yield [fix_step(a, tasks, FIX_WEB_STEP, failed, "the browser check failed.", FIX_WEB_STEP, f"{WEBTEST_STEP} FAILED")]
    for k in bad:
        report = last_report(evs, _web_test_id(k))
        if last_verdict(evs, _web_test_id(k)) == BLOCKED and _no_browser_tools(report):
            yield from _no_tools_steps(a, cfg, batches[k], _web_test_id(k, True))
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


def _preflight_head(a):
    """-> the sha of the preflight marker of this stage's feature folder ('' when none): the base a red test is compared with.
    Read here, not via branches/graph: importing them makes an import cycle (graph -> phases -> branches -> graph)."""
    name = str(getattr(a, "feature", None) or getattr(a, "stage", ""))  # the name graph._name gives
    try:
        with open(os.path.join(a.dir, WORK_DIR, name.split("/phases/")[0], PREFLIGHT_MARKER), encoding="utf-8") as f:
            return str(json.load(f).get("head", ""))
    except (OSError, ValueError, AttributeError):
        return ""


def _triage_step(a, report, base_head):
    """Script after a failed final-test: rerun the failing test files alone; then on the preflight head (steps_finaltest.py)."""
    cmd = f"{tool_cmd('pipeline/steps_finaltest.py')} --dir {shlex.quote(a.dir)} --stage {a.stage} --report {shlex.quote(report)}"
    cmd += f" --base-head {shlex.quote(base_head)}" if base_head else ""
    return step(
        FINALTEST_TRIAGE_STEP,
        "script",
        None,
        cmd,
        {DONE, FAIL, BLOCKED},
        None,
        "final-test FAILED: rerun its failing test files alone, then on the preflight head (by script)",
    )


# noassert: a phase generator named for the test phase, not a test; its callers assert on the steps it yields
def test_phases(a, cfg, flags, tasks, evs):
    """Final verification, each with one bounded fix round when it comes back FAIL. A failed run is triaged first: flaky -> no fix; FAIL or BLOCKED (red on base too) -> the fix plan, whose prompt holds FINAL_BASE_RED_RULE: each base-red failure is fixed or marked with a backlog entry; final-test-2 must come back DONE."""
    ids = ", ".join(t["id"] for t in tasks)
    yield [
        _with_head(a, cfg, _final_test_step(a, cfg, ids, "final-test", {DONE, FAIL}, {PASS, FAIL}))
    ]  # a red result is not a stop: one bounded fix round first, then the lead
    latest = "final-test"
    if last_verdict(evs, latest) == "FAIL" and _head_moved(a, cfg, evs, latest):  # the report is old: judge the code as it is now before planning fixes
        latest = FINAL_TEST_RERUN_STEP
        yield [_with_head(a, cfg, _final_test_step(a, cfg, ids, latest, {DONE, FAIL}, {PASS, FAIL}))]
    if latest == FINAL_TEST_RERUN_STEP and last_verdict(evs, latest) is not None and not _ran_on_current_head(a, cfg, evs, latest):
        latest = "final-test"  # a rerun on an older head says nothing about the code now: the failed run decides again
    if last_verdict(evs, latest) == "FAIL":
        yield [_triage_step(a, last_report(evs, latest), _preflight_head(a))]
        triage = last_verdict(evs, FINALTEST_TRIAGE_STEP)
        if triage is None:  # the triage has not run yet: the driver runs it, then asks again with its verdict
            return
        if triage != DONE:  # FAIL (red on the stage head only) or BLOCKED (red on the preflight head too): the fix plan; DONE is flaky, no fix
            plan = fix_step(
                a,
                tasks,
                "fix-plan-test",
                [last_report(evs, latest)],
                "the final verification (full test suite and checks) failed.",
                "fix-plan-test",
                "final-test FAILED",
            )
            yield [{**plan, "prompt": plan["prompt"] + FINAL_BASE_RED_RULE}]
            yield [_final_test_step(a, cfg, ids, "final-test-2", {DONE}, {PASS})]  # after the fix tasks have run
    if flags["ui"]:  # after final-test: the browser check needs the rebuilt WASM, and a failed suite makes it pointless
        yield from _web_test_phases(a, cfg, tasks, evs)
