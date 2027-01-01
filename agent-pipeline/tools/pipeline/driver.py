"""Wave execution: call orch.py, run each dispatch as a headless claude session, record metrics."""

import contextlib
import functools
import io
import json
import os
import re
import subprocess as subprocess  # re-export: the script-step tests patch driver.subprocess
import sys
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor
from concurrent.futures import wait as futures_wait
from datetime import UTC, datetime

from . import claude, claude_proc, docs_commit, exam_metrics, examiner_checkout, gate_workers, merge_settle, metrics, overload_wait, slow_suite, util
from . import session as session_mod
from .audit_archive import archive_stage_report
from .audit_phases import audit_dir_of
from .caller_stream import CallerStream
from .cli_orch_verdicts import wip_commit
from .configuration import (
    AUDITORS,
    BLOCKED,
    CLAUDE_RC_PREFIX,
    ENV_GATE_KIND,
    ENV_GUARD_ALLOW,
    ENV_GUARD_JOB,
    ENV_GUARD_LOG,
    ENV_GUARD_MAIN,
    ENV_GUARD_WORKTREE,
    ENV_OUTPUT_FILES,
    ENV_REVIEW_DIR,
    ENV_SCRATCH_DIR,
    ESCALATE,
    EV_DISPATCH,
    EV_PROVIDER_FALLBACK,
    EV_SESSION_END,
    FIX_PLAN,
    GATE_KIND_MUTATION,
    GUARD_LOG_FILE,
    MAX_PARALLEL_TASKS_DEFAULT,
    MAX_PARALLEL_TASKS_KEY,
    OVERLOAD_GAVE_UP,
    PGID_FILE_NAME,
    REPORT_TASK_TYPE,
    REPORTS_DIR,
    REVIEWER,
    SCRATCH_DIR,
    SCRATCH_ENV,
    SESSION_END_EXIT_CODE,
    SESSION_END_STOPPED,
    SESSION_END_STOPPED_BY,
    SESSION_END_TURN_CAP,
    SESSION_END_WALL_CAP,
    SESSION_TIMEOUT_RESULT,
    VERDICT_PREFIX,
    VIBE_ERROR_KEEP,
    VIBE_FAILURE_TURN_CAP,
    VIBE_REFUSAL_LOG,
    WORK_DIR,
    WORKTREE_CWD_AGENTS,
    project,
    test_env,
)
from .configuration.event_causes import EVENT_EXTRA_ROUND_KEY
from .configuration.exam_batches import EXAM_METRICS_KEY
from .configuration.handoff import SYSTEM_KEY
from .configuration.step_texts import NO_TURN_REPORT
from .configuration.turn_limits import EV_TURN_LIMIT
from .driver_script import SCRIPT_PREFIX as SCRIPT_PREFIX  # re-export: callers name the script step through driver
from .driver_script import run_script, script_step_limit
from .driver_script import script_timeout as script_timeout  # re-export, as above
from .event_cause import extra_round
from .open_findings import looks_of
from .plan_files import task_outputs, task_type
from .providers import route_of
from .report_input import set_aside
from .steps_fields import escalate_reason, task_type_field
from .turn_caps import cap_of, reached_limit
from .unfinished import cut_report, never_ran
from .util import read_jsonl, read_text, run_py, work_path, write_text
from .worktrees import job_info, review_begin, review_reset, review_root


def orch(cmd, stage, run_dir, *extra) -> dict:
    """Run orch.py, -> its parsed json line."""
    r = run_py("orch.py", cmd, "--stage", stage, "--dir", run_dir, *extra)
    lines = [line for line in r.stdout.splitlines() if line.strip()]
    if r.returncode or not lines:
        return {"action": "ask_main", "message": f"orch {cmd} failed: {(r.stderr or r.stdout).strip()[-200:]}"}
    try:
        return json.loads(lines[-1])
    except ValueError:  # a stray non-JSON line on stdout: the answer is lost, ask the lead instead of crashing the wave
        return {"action": "ask_main", "message": f"orch {cmd} gave no JSON: {lines[-1][:200]}"}


def orch_inproc(cmd, stage, run_dir, *extra) -> dict:
    """Same result as `orch`, in this process (no 100 ms interpreter start per call); `next` returns its decision as a value. Used by the dry run.
    The output of the call itself is captured; the lines other threads print meanwhile reach the real stdout / stderr."""
    from . import cli_orch

    out, err = io.StringIO(), io.StringIO()
    real_out, real_err = sys.stdout, sys.stderr  # captured at call start, before the redirect
    code, value = 0, None
    with contextlib.redirect_stdout(CallerStream(real_out, out)), contextlib.redirect_stderr(CallerStream(real_err, err)):
        try:
            value = cli_orch.main([cmd, "--stage", stage, "--dir", run_dir, *extra])
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
            if isinstance(e.code, str):
                print(e.code, file=err)
        except Exception as e:  # noqa: BLE001  # KEEP: the subprocess `orch` answered ask_main on any failure; keep that contract
            code = 1
            print(repr(e), file=err)
    if cmd == "next" and not code and isinstance(value, dict):
        return value
    lines = [line for line in out.getvalue().splitlines() if line.strip()]
    if code or not lines:
        return {"action": "ask_main", "message": f"orch {cmd} failed: {(err.getvalue() or out.getvalue()).strip()[-200:]}"}
    return json.loads(lines[-1])


def dispatch_task(c, d) -> str | None:
    """-> the task id of dispatch D: `orch next` strips it from the dispatch, the dispatch event in the log keeps it."""
    return d.get("task") or next((e.get("task") for e in read_jsonl(c.log) if e["ev"] == EV_DISPATCH and e["id"] == d["id"]), None)


def scratch_env(c) -> dict[str, str]:
    """-> env for an agent session: the stage scratch dir (created) as ENV_SCRATCH_DIR and as TMPDIR, unless `env` of pipeline.json sets TMPDIR."""
    d = os.path.join(os.path.abspath(c.w), SCRATCH_DIR)
    os.makedirs(d, exist_ok=True)
    env = {ENV_SCRATCH_DIR: d}
    if SCRATCH_ENV not in test_env(project(c.dir), c.dir):
        env[SCRATCH_ENV] = d
    return env


def _dev_job(c, d):
    """-> the job worktree info of dev dispatch D (WORKTREE_CWD_AGENTS only), or None when there is none."""
    if d["agent"] not in WORKTREE_CWD_AGENTS or not project(c.dir).get("worktrees"):
        return None
    return job_info(c, dispatch_task(c, d) or "", create=False)


def session_cwd(c, d) -> str:
    """-> the dir the session of dispatch D runs in: the job worktree root for the dev roles when worktrees are on, else (and for every other role) the project dir."""
    info = _dev_job(c, d)
    return info["root"] if info else c.dir


def guard_env(c, d) -> dict[str, str]:
    """-> env that binds a dev session to its job worktree (write_guard): the one tree it may write, the main checkout denied, the reports and scratch dirs allowed. {} with no job worktree."""
    info = _dev_job(c, d)
    if not info:
        return {}
    task = dispatch_task(c, d) or ""
    return {
        ENV_GUARD_WORKTREE: info["root"],
        ENV_GUARD_MAIN: os.path.abspath(c.dir),
        ENV_GUARD_ALLOW: os.pathsep.join([os.path.join(c.w, REPORTS_DIR), os.path.join(c.w, SCRATCH_DIR)]),
        ENV_GUARD_JOB: task,
        ENV_GUARD_LOG: os.path.join(c.w, GUARD_LOG_FILE),
    }


def output_env(c, d) -> dict[str, str]:
    """-> ENV_OUTPUT_FILES for dev dispatch D: the work-folder files its task's Outputs line names, as os.pathsep list (absolute, under the main checkout's WORK_DIR,
    with the symlinks on the way to WORK_DIR resolved and those below it kept, so the guard refuses them). Only a Type: report task gets them; only those files may be written outside the worktree; a '..' path or one outside WORK_DIR is left out. {} when the task is not a report or names none."""
    tid = dispatch_task(c, d)
    if not tid:
        return {}
    text = read_text(os.path.join(c.w, f"{tid}.md"))
    if task_type(text) != REPORT_TASK_TYPE:
        return {}
    main_work = os.path.join(os.path.abspath(c.dir), WORK_DIR)
    paths = []
    for p in task_outputs(text):
        if ".." in p.split("/"):
            continue
        path = os.path.normpath(p if os.path.isabs(p) else os.path.join(os.path.abspath(c.dir), p))
        if not path.startswith(main_work + os.sep):
            continue
        path = os.path.join(os.path.realpath(main_work), os.path.relpath(path, main_work))
        if path not in paths:
            paths.append(path)
    return {ENV_OUTPUT_FILES: os.pathsep.join(paths)} if paths else {}


def safe_run_one(c, d, workers: dict[str, str] | None = None) -> tuple[dict, dict, dict]:
    """run_one for the slot pool: an exception becomes a BLOCKED result and the report is still recorded,
    so one crashing dispatch does not abort the other steps."""
    try:
        return run_one(c, d, workers)
    except Exception as e:  # noqa: BLE001  # KEEP: one crashing dispatch becomes BLOCKED, never a pass; the wave goes on
        f = work_path(c.w, f"report-{d['id']}.md", create=True)
        u = dict(claude.usage({}), error=True, result=f"{VERDICT_PREFIX}BLOCKED\nwave: dispatch {d.get('id', '?')} crashed: {e!r}")
        if not read_text(f).strip():
            write_text(f, u["result"])
        return d, u, orch("report", c.stage, c.dir, "--id", d["id"])


def _driver_stopped(u) -> bool:
    """-> True when the driver's stop cut the session of usage U. A vibe run that hit its own limit has its reason text in `stopped`: it is reported."""
    return u.get("stopped") is True


def session_end_reason(u) -> str:
    """-> why a dispatch's session ended with no report, from its usage U: driver stop, wall cap, turn cap or claude exit code, else the first
    line of its result."""
    if _driver_stopped(u):
        return SESSION_END_STOPPED_BY.format(claude_proc.STOP_SIGNAL) if claude_proc.STOP_SIGNAL else SESSION_END_STOPPED
    result = u.get("result") or ""
    if result.startswith(SESSION_TIMEOUT_RESULT):
        return SESSION_END_WALL_CAP + result.removeprefix(SESSION_TIMEOUT_RESULT)  # the rest names the setting
    if u.get("cap_hit"):
        return SESSION_END_TURN_CAP.format(u.get("turn_cap", 0))
    rc = re.match(re.escape(CLAUDE_RC_PREFIX) + r"(-?\d+)", result)
    if rc:
        return SESSION_END_EXIT_CODE.format(rc.group(1))
    return result.splitlines()[0] if result else "no result"


def _session_end(c, d, u) -> None:
    """One session_end event in the stage's orch.jsonl: the dispatch id and the reason its session ended with no report."""
    util.append_event(c.log, {"ev": EV_SESSION_END, "id": d["id"], "reason": session_end_reason(u)})


def _keep_refusals(c, d, role, refused) -> str:
    """Append every refused call of a failed vibe run to the stage folder's VIBE_REFUSAL_LOG, one JSON line per call with its dispatch and role (in full: the run's home that held the logs is gone). -> that log's path, '' when no call was refused."""
    if not refused:
        return ""
    path = os.path.join(util.paths(c)[0], VIBE_REFUSAL_LOG)
    for call in refused:
        util.append_jsonl(path, {**call, "dispatch": d["id"], "role": role})
    return path


def _count_fallback(c, d, role, u) -> None:
    """A clean failure of a non-claude provider that reran on claude (usage `failed_provider`): one provider_fallback event (provider, role, dispatch, kind, error, seconds of the failed run, refused_log: where its refused calls are kept) in the stage's orch.jsonl."""
    if u.get("failed_provider"):
        util.append_event(
            util.paths(c)[1],
            {
                "ev": EV_PROVIDER_FALLBACK,
                "provider": u["failed_provider"],
                "role": role,
                "dispatch": d["id"],
                "kind": u.get("vibe_failure_kind", ""),
                "error": str(u.get("vibe_failure_error") or "")[:VIBE_ERROR_KEEP],
                "seconds": u.get("vibe_failure_seconds", 0),
                "refused_log": _keep_refusals(c, d, role, u.get("vibe_refused") or []),
            },
        )


def _route(c, d) -> tuple[str | None, int | None]:
    """-> route_of D. A fix plan of a stage that lost one to the turn cap of another provider stays on claude: its next ones read as much and end there too."""
    role, tier = route_of(d)
    lost = role == FIX_PLAN and any(
        e.get("ev") == EV_PROVIDER_FALLBACK and e.get("role") == role and e.get("kind") == VIBE_FAILURE_TURN_CAP for e in read_jsonl(util.paths(c)[1])
    )
    return (None, None) if lost else (role, tier)


def _dev_session(c, d, f, args, workers: dict[str, str] | None = None) -> dict:
    """One dev session in its job worktree, with the write guard env; the route of its dispatch
    (_route) picks the provider. `workers` is the test worker cap of its step."""
    role, tier = _route(c, d)
    start = functools.partial(
        session_mod.session_of(c),
        cwd=session_cwd(c, d),
        done_file=f,
        env_extra={
            **scratch_env(c),
            **(workers or {}),
            **session_mod.report_env(d["agent"], f, dispatch_task(c, d) or ""),
            **session_mod.plan_env(d["agent"], c.w),
            **guard_env(c, d),
            **output_env(c, d),
        },
        pgid_file=os.path.join(c.w, PGID_FILE_NAME),
        role=role,
        tier=tier,
    )
    u = start(args)
    _count_fallback(c, d, role, u)
    return u


def _review_session(c, d, f, args, workers: dict[str, str] | None = None) -> tuple[dict, bool]:
    """One reviewer session with mutation checks in the job worktree; the script puts it back whatever
    the session does. `workers` is the test worker cap of its step. -> (usage, reset failed)."""
    task = dispatch_task(c, d) or ""
    why = review_begin(c, task)
    if why:
        return dict(claude.usage({}), error=True, result=f"{VERDICT_PREFIX}BLOCKED\nreview not started: {why}"), False
    try:
        u = session_mod.session_of(c)(
            args,
            c.dir,
            done_file=f,
            env_extra={
                **scratch_env(c),
                **(workers or {}),
                **util.limit_env(c.dir),  # the job worktree may hold no pipeline.json: a mutation check reads its limit here
                **session_mod.report_env(d["agent"], f, dispatch_task(c, d) or ""),
                ENV_REVIEW_DIR: review_root(c, task),
                ENV_GATE_KIND: GATE_KIND_MUTATION,
            },
            pgid_file=os.path.join(c.w, PGID_FILE_NAME),
        )
    finally:
        bad = review_reset(c, task)
    if bad:
        return dict(u, error=True, result=f"{VERDICT_PREFIX}BLOCKED\nreview reset failed: {bad}"), True
    return u, False


def _script_step(c, d, workers) -> dict:
    """A script step; a gate timeout of an overloaded host is waited out and the step rerun (overload_wait), BLOCKED when it never passes.
    A rerun drops the slow-suite rows of the attempt before it: only the last attempt's rows stay."""
    step, host = dispatch_task(c, d), overload_wait.host_of(c)
    rows = slow_suite.mark(c.w)

    def attempt() -> dict:
        slow_suite.rollback(c.w, rows)
        return run_script(d["prompt"], c.dir, timeout=script_step_limit(project(c.dir), d["prompt"], c.dir), step=step, stage_dir=c.w, env_extra=workers)

    def is_timeout(u) -> bool:
        return overload_wait.only_timeouts(u["result"])

    u, gave_up = overload_wait.with_waits(lambda: merge_settle.run_settled(attempt, step, host), is_timeout, host)
    if host and host.stopping() and is_timeout(u):  # the stop ended the wait: no report, the relaunch runs the step again
        return dict(u, stopped=True)
    if gave_up:
        return dict(u, error=True, result=f"{VERDICT_PREFIX}{BLOCKED}\n{OVERLOAD_GAVE_UP}\n{u['result']}")
    return u


def _fill_report(c, d, u, f, reset_failed) -> None:
    """Write the report file F of dispatch D from its usage U where the session left none, or where the reset before a review failed (RESET_FAILED).
    A session with no model turn wrote no report: one that stands there is not its own, and the dispatch is no try of its role (NO_TURN_REASON)."""
    empty = d["agent"] != "script" and never_ran(u)
    if empty:
        set_aside(f)
    if not read_text(f).strip():  # the session ended with no report: its work in progress goes to the job branch before the next try
        wip_commit(c.dir, c.stage, {**d, "task": dispatch_task(c, d)})
        if empty or u.get("error"):  # a failed session that wrote no report: log why it ended
            _session_end(c, d, u)
        write_text(f, NO_TURN_REPORT.format(why=session_end_reason(u)) if empty else cut_report(d["agent"], dispatch_task(c, d) or "", u))
    elif reset_failed:  # the reviewer already wrote a report: the failed reset still decides the verdict, its text stays below
        write_text(f, u["result"] + "\n\n" + read_text(f))


def run_one(c, d, workers: dict[str, str] | None = None) -> tuple[dict, dict, dict]:
    """Run dispatch D to its report. `workers` is the test worker cap of the step (run_slots gives each start its share of the host CPUs); None means no cap."""
    workers = workers or {}
    f = work_path(c.w, f"report-{d['id']}.md", create=True)
    reset_failed = False
    if d["agent"] == "script":
        u = _script_step(c, d, workers)
    else:
        cap = cap_of(c, d["agent"], dispatch_task(c, d), len(looks_of(f)))
        dev_dirs = (
            (os.path.join(c.dir, WORK_DIR),) if d["agent"] in WORKTREE_CWD_AGENTS else ()
        )  # dev reads the stage reports and scratch under the project .work
        args = claude.claude_args(
            d["agent"],
            d["model"],
            d.get("effort"),
            d["prompt"],
            run_dir=c.dir,
            max_turns=cap.turns,
            scratch=scratch_env(c)[ENV_SCRATCH_DIR],
            add_dirs=dev_dirs,
        )
        args = cap.args(claude.with_system(args, d.get(SYSTEM_KEY, "")))
        if d["agent"] != REVIEWER:  # dev runs in its job worktree with the write guard env; the read-only roles keep the project dir
            with docs_commit.no_edits_left(c, d), examiner_checkout.edits_named(c, d):
                u = _dev_session(c, d, f, args, workers)
        else:
            u, reset_failed = _review_session(c, d, f, args, workers)
    if reached_limit(u):  # orch report reads it: only then does work left in the report count against it (unfinished.with_left)
        util.append_event(c.log, {"ev": EV_TURN_LIMIT, "id": d["id"]})
    if _driver_stopped(u):  # the driver is stopping: the session has no answer, so the report is not written
        _session_end(c, d, u)
        wip_commit(c.dir, c.stage, {**d, "task": dispatch_task(c, d)})  # a cut keeps the worktree's work: WIP commit on the job branch
        return d, u, {}
    _fill_report(c, d, u, f, reset_failed)
    rep = orch("report", c.stage, c.dir, "--id", d["id"])
    if d["agent"] in AUDITORS:  # the driver archives a stage sec or arch report (audit_archive); the auditor never writes history
        archive_stage_report(d["agent"], c.w, dispatch_task(c, d), c.stage, rep.get("verdict", ""), lambda: audit_dir_of(c, project(c.dir)), datetime.now(UTC))
    if rep.get("verdict") == ESCALATE:  # the session row names the escalation (session fields, metrics._add_optional)
        u = {**u, "escalate_reason": escalate_reason(read_text(f))}
    return d, u, rep


def _step_result(d, f) -> tuple[dict, dict, dict]:
    """-> the result of step D whose pool future F ended: its safe_run_one result, or BLOCKED when the
    future raised (the backstop: safe_run_one catches its own errors)."""
    e = f.exception()
    if e is None:
        return f.result()
    u = dict(claude.usage({}), error=True, result=f"{VERDICT_PREFIX}BLOCKED\nwave: dispatch {d.get('id', '?')} crashed: {e!r}")
    return d, u, {"verdict": BLOCKED}


def _pool_size(c) -> int:
    """-> the step pool's worker count: the task cap (MAX_PARALLEL_TASKS_KEY) plus 1, so a merge step never queues behind a full pool."""
    return int(project(c.dir).get(MAX_PARALLEL_TASKS_KEY) or MAX_PARALLEL_TASKS_DEFAULT) + 1


def _record_step(c, tasks: dict, out) -> None:
    """Record one finished step: its session line, with the task type of its task file."""
    d, u, rep = out
    tid = tasks.get(d["id"], "")
    tt = task_type_field(c.dir, c.stage, tid) if tid else ""
    row = {
        **u,
        **({"task_type": tt} if tt else {}),
        EVENT_EXTRA_ROUND_KEY: extra_round(d),
        EXAM_METRICS_KEY: exam_metrics.session_fields(c.w, d["id"], u),
    }  # task_type: the Type header of the task file, absent when it has none
    metrics.session_line(c, d["id"], d["agent"], d["model"], row, rep.get("verdict", ""), tid, rep.get("why", ""))


def _mark_running(c, ds) -> None:
    """Write the ids of the steps DS as in flight (the decision waits for them); none clears the file."""
    ids = [d["id"] for d in ds]
    if ids:
        util.write_live_dispatch_ids(c.w, ids)
    else:
        util.clear_live_dispatch_ids(c.w)


def _admit_batch(act, admit) -> tuple[list, str | None]:
    """The dispatches of decision ACT that `admit` lets start, in order, and the limit message of the first refused one (None when all pass).
    A refused dispatch ends the batch: the ones after it are not admitted."""
    batch: list[dict] = []
    for d in act["dispatches"]:
        limit = admit(d)
        if limit:
            return batch, limit
        batch.append(d)
    return batch, None


def _start_batch(c, pool, running: dict, batch) -> None:
    """Submit the admitted BATCH to POOL and record each in RUNNING (pool future -> dispatch).
    The first start gets the CPU share of the whole batch; later starts get the steps running when they start (gate_workers.env)."""
    for i, d in enumerate(batch):
        _mark_running(c, [*running.values(), d])  # in flight before its thread starts
        share = len(running) + (len(batch) if i == 0 else 1)
        running[pool.submit(safe_run_one, c, d, gate_workers.env(share))] = d


def run_slots(c, ask, admit, *, pool=None, wait=futures_wait) -> dict:
    """The slot loop, on the main thread (the stop handler installs here): ask for the next decision,
    start its dispatches in the pool, wait for the first step to finish, record it, ask again.
    A start gets the test worker share of the steps running when it starts, itself included (gate_workers.env);
    the first start of a dispatch batch shares with the whole admitted batch.
    `admit(d)` -> a 'limit: ...' message refuses a start: nothing new starts, the running steps end,
    and {"action": "limit", "message": msg} comes back.
    With no step running, a decision that is not a dispatch comes back as it is (done, ask_main, wait).
    `pool` and `wait` are injectable: a test or replay runs on a virtual clock."""
    own = pool is None
    if own:
        pool = ThreadPoolExecutor(max_workers=_pool_size(c))
    running: dict = {}  # pool future -> dispatch
    limit = None
    with claude.kill_on_signal():
        try:
            while True:
                act = {"action": "wait"} if limit else ask()
                if limit is None and act.get("action") == "dispatch":
                    batch, limit = _admit_batch(act, admit)
                    _start_batch(c, pool, running, batch)
                if not running:
                    if limit:
                        return {"action": "limit", "message": limit}
                    if act.get("action") == "dispatch":  # an empty decision starts nothing: ask again
                        continue
                    return act
                done, _ = wait(list(running), return_when=FIRST_COMPLETED)
                tasks = c.tasks()  # read here: a step started after the loop began is in the log only now
                for f in done:
                    _record_step(c, tasks, _step_result(running.pop(f), f))
                _mark_running(c, running.values())
        finally:
            util.clear_live_dispatch_ids(c.w)
            if own:
                pool.shutdown(wait=True)
