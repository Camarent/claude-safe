"""Wave execution: call orch.py, run each dispatch as a headless claude session, record metrics."""

import contextlib
import io
import json
import math
import os
import re
import shlex
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor
from concurrent.futures import wait as futures_wait
from datetime import UTC, datetime

from . import claude, claude_proc, gate_workers, metrics, slow_suite, util
from . import session as session_mod
from .audit_archive import archive_stage_report
from .audit_phases import audit_dir_of, save_audit_reply
from .cli_orch_verdicts import wip_commit
from .configuration import (
    ACCEPTANCE_STEP,
    AUDIT_ESCALATE_SUFFIX,
    AUDITORS,
    BLOCKED,
    CLAUDE_RC_PREFIX,
    ENV_AGENT_KIND,
    ENV_GATE_KIND,
    ENV_GUARD_ALLOW,
    ENV_GUARD_JOB,
    ENV_GUARD_LOG,
    ENV_GUARD_MAIN,
    ENV_GUARD_WORKTREE,
    ENV_OUTPUT_FILES,
    ENV_REPORT_FILE,
    ENV_REVIEW_DIR,
    ENV_SCRATCH_DIR,
    ESCALATE,
    EV_DISPATCH,
    EV_PROVIDER_FALLBACK,
    EV_SESSION_END,
    GATE_KIND_MUTATION,
    GUARD_LOG_FILE,
    MAX_PARALLEL_TASKS_DEFAULT,
    MAX_PARALLEL_TASKS_KEY,
    PGID_FILE_NAME,
    REPORT_TASK_TYPE,
    REPORTS_DIR,
    REVIEWER,
    REVIEWER_ENV_GATE,
    SCRATCH_DIR,
    SCRATCH_ENV,
    SCRIPT_OUTPUT_MAX,
    SESSION_END_EXIT_CODE,
    SESSION_END_STOPPED,
    SESSION_END_STOPPED_BY,
    SESSION_END_TURN_CAP,
    SESSION_END_WALL_CAP,
    SESSION_TIMEOUT_RESULT,
    TOOLS_DIR,
    VERDICT_PREFIX,
    VIBE_ERROR_KEEP,
    VIBE_REFUSAL_LOG,
    WORK_DIR,
    WORKTREE_CWD_AGENTS,
    project,
    test_env,
)
from .plan_files import task_outputs, task_type
from .pr_checks import checks_timeout
from .providers import route_of
from .steps_fields import escalate_reason, task_type_field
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
    """Same result as `orch`, in this process (no 100 ms interpreter start per call); `next` returns its decision as a value. Used by the dry run."""
    from . import cli_orch

    out, err = io.StringIO(), io.StringIO()
    code, value = 0, None
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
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


SCRIPT_PREFIX = f"python3 -I {TOOLS_DIR}/"
SCRIPT_ELIDED = "...\n"  # marks the part of a script step's output cut from the middle (_report_text)


def script_timeout() -> float:
    """Seconds one script step may run: env ORCH_SCRIPT_TIMEOUT, else SCRIPT_TIMEOUT_S."""
    return util.script_timeout()


def script_step_limit(cfg) -> float:
    """Driver limit of one script step: the script limit plus the PR checks wait, so a PR step reports pending checks before the driver kills it."""
    return script_timeout() + checks_timeout(cfg)


def _say(line: str) -> None:
    """One progress line of a script step, on stderr: stdout is the orch JSON channel (orch_inproc parses its last line)."""
    sys.stderr.write(f"{line}\n")
    sys.stderr.flush()


def _wait(p, limit: float, cmd: str) -> tuple:
    """p.communicate() up to limit seconds, with a heartbeat line every HEARTBEAT_S tool setting seconds. Raises TimeoutExpired at the limit, as communicate does."""
    beat = float(util.tool_setting("HEARTBEAT_S"))
    waited = 0.0  # seconds of the limit the waits so far used: each wait that times out used its full chunk
    while True:
        chunk = min(beat, limit - waited)
        try:
            return p.communicate(timeout=chunk)
        except subprocess.TimeoutExpired:
            waited += chunk
            if waited >= limit:
                raise
            _say(f"script heartbeat: {waited:.0f}s of {limit:.0f}s, still running: {cmd[:80]}")


def run_script(cmd, cwd, timeout=None, step=None, stage_dir=None, env_extra=None) -> dict:
    """A no-model step: only commands under tools/ run. timeout: this step's own limit (None = script_timeout()). step: the driver step id; a timed-out ACCEPTANCE_STEP is BLOCKED `timed out, not verified` and gets a slow-suite row in STAGE_DIR, any other timeout is FAIL. env_extra: env names set for the command over the process env (they replace an inherited value). -> session dict with the output as result. Prints a start line, heartbeat lines while it runs, and a result line (verdict, seconds) to stderr."""
    limit = timeout or script_timeout()
    t0 = time.time()
    _say(f"script start: step {step or '-'} at {time.strftime('%H:%M:%S')}, timeout {limit:.0f}s: {cmd[:80]}")
    res = _run_script(cmd, cwd, limit, step, stage_dir, t0, env_extra)
    verdict = res.get("result", "").split("\n", 1)[0].removeprefix(VERDICT_PREFIX).strip()
    _say(f"script result: {verdict or 'none'} in {time.time() - t0:.0f}s: {cmd[:80]}")
    return res


def _run_script(cmd, cwd, limit, step, stage_dir, t0, env_extra) -> dict:
    """The step itself: the command runs in its own session, the limit kills it. -> session dict (see run_script)."""
    if not cmd.startswith(SCRIPT_PREFIX):
        return dict(claude.usage({}), error=True, result=f"{VERDICT_PREFIX}FAIL\nwave: refused script {cmd[:80]}")
    if not math.isfinite(limit):  # inf or NaN never reaches the wait: it would heartbeat forever with no limit
        return dict(claude.usage({}), seconds=0, error=True, result=f"{VERDICT_PREFIX}FAIL\nwave: script could not run: non-finite limit {limit}")
    try:
        p = claude.track(
            subprocess.Popen(
                shlex.split(cmd),
                cwd=cwd,
                env={**os.environ, **(env_extra or {})},
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
        )  # own group: a timeout kills servers and builds the script started too
        try:
            stdout, stderr = _wait(p, limit, cmd)
        except BaseException:  # timeout, Ctrl-C: the script lives in its own session and would outlive the driver
            claude.kill_group(p)
            p.communicate()
            raise
        finally:
            claude.untrack(p)
        r = subprocess.CompletedProcess(p.args, p.returncode, stdout, stderr)
    except subprocess.TimeoutExpired:
        seconds = time.time() - t0
        if step == ACCEPTANCE_STEP:  # slow-suite incident: BLOCKED, not FAIL; the retro row says which limit was hit
            slow_suite.record(stage_dir, os.path.basename(os.path.abspath(cwd)), step, seconds, limit)
            return dict(
                claude.usage({}),
                seconds=round(seconds),
                error=True,
                result=f"{VERDICT_PREFIX}{BLOCKED}\nwave: {slow_suite.REASON}: {limit:.0f}s limit: {cmd[:80]}",
            )
        return dict(
            claude.usage({}),
            seconds=round(seconds),
            error=True,
            result=f"{VERDICT_PREFIX}FAIL\nwave: script timed out after {limit:.0f}s: {cmd[:80]}",
        )
    except (OSError, ValueError, OverflowError) as e:  # unparsable command, missing cwd or binary, a non-finite limit: an error result, the driver goes on
        return dict(claude.usage({}), seconds=round(time.time() - t0), error=True, result=f"{VERDICT_PREFIX}FAIL\nwave: script could not run: {e}")
    out = _report_text(r.stdout, r.stderr)
    return dict(claude.usage({}), seconds=round(time.time() - t0), error=bool(r.returncode), result=out)


def _report_text(stdout: str, stderr: str) -> str:
    """-> the report of a script step: stdout then stderr, at most SCRIPT_OUTPUT_MAX chars. The VERDICT first line and the stdout text (its tail: the BLOCKED reason) are kept first; the stderr progress lines fill what is left, so a long poll never pushes the reason out."""
    out = stdout + stderr
    if len(out) <= SCRIPT_OUTPUT_MAX:
        return out
    first, _, after = stdout.partition("\n")
    if first.startswith(VERDICT_PREFIX):
        head, rest = first + "\n", after
        head = head[: max(0, SCRIPT_OUTPUT_MAX - len(SCRIPT_ELIDED))]  # a VERDICT line that is itself too long is cut
    else:
        head, rest = "", stdout
    room = max(0, SCRIPT_OUTPUT_MAX - len(head) - len(SCRIPT_ELIDED))
    if len(rest) >= room:  # the stdout text alone fills the room: its tail wins
        return head + SCRIPT_ELIDED + _tail(rest, room)
    return head + rest + SCRIPT_ELIDED + _tail(stderr, room - len(rest))


def _tail(text: str, count: int) -> str:
    """-> the last COUNT chars of TEXT; none for a count of zero or less."""
    return text[max(0, len(text) - count) :] if count > 0 else ""


def dispatch_task(c, d) -> str | None:
    """-> the task id of dispatch D: `orch next` strips it from the dispatch, the dispatch event in the log keeps it."""
    return d.get("task") or next((e.get("task") for e in read_jsonl(c.log) if e["ev"] == EV_DISPATCH and e["id"] == d["id"]), None)


def _auditor_turns(c, d):
    """-> the `--max-turns` of an auditor session: the larger escalation cap for the Opus rerun (step id ends with the escalate suffix), else the normal cap."""
    cfg = project(c.dir)
    return cfg.get("auditor_escalate_max_turns" if (dispatch_task(c, d) or "").endswith(AUDIT_ESCALATE_SUFFIX) else "auditor_max_turns")


def scratch_env(c) -> dict[str, str]:
    """-> env for an agent session: the stage scratch dir (created) as ENV_SCRATCH_DIR and as TMPDIR, unless pipeline.json test_env sets TMPDIR."""
    d = os.path.join(os.path.abspath(c.w), SCRATCH_DIR)
    os.makedirs(d, exist_ok=True)
    env = {ENV_SCRATCH_DIR: d}
    if SCRATCH_ENV not in test_env(project(c.dir), c.dir):
        env[SCRATCH_ENV] = d
    return env


def reviewer_env(c) -> dict[str, str]:
    """-> env a reviewer session gets from the reviewer_env setting: the listed variables from os.environ (else from test_env), or the whole test_env when the setting is REVIEWER_ENV_GATE. {} by default; a listed name set nowhere is left out."""
    cfg = project(c.dir)
    tenv = test_env(cfg, c.dir)
    setting = cfg.get("reviewer_env") or []
    if setting == REVIEWER_ENV_GATE:
        return dict(tenv)
    env = {}
    for name in setting:
        value = os.environ.get(name, tenv.get(name))
        if value is not None:
            env[name] = value
    return env


def _dev_job(c, d):
    """-> the job worktree info of dev dispatch D (WORKTREE_CWD_AGENTS only), or None when there is none."""
    if d["agent"] not in WORKTREE_CWD_AGENTS or not project(c.dir).get("worktrees"):
        return None
    return job_info(c, dispatch_task(c, d) or "", create=False)


def session_cwd(c, d) -> str:
    """-> the dir the session of dispatch D runs in: the job worktree root for the dev roles when worktrees are on, else the project dir. Reviewer and read-only roles keep the project dir."""
    info = _dev_job(c, d)
    return info["root"] if info else c.dir


def guard_env(c, d) -> dict[str, str]:
    """-> env that binds a dev session to its job worktree (write_guard): the one tree it may write, the main checkout denied, the reports and scratch dirs allowed. {} when there is no job worktree."""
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
    """-> True when the driver's stop cut the session of usage U. A vibe run that hit its own limit has the reason text in `stopped`: it ended, and is reported."""
    return u.get("stopped") is True


def session_end_reason(u) -> str:
    """-> why a dispatch's session ended with no report, from its usage U: the driver stop, the wall cap, the turn cap, the claude exit code; else the first line of its result."""
    if _driver_stopped(u):
        return SESSION_END_STOPPED_BY.format(claude_proc.STOP_SIGNAL) if claude_proc.STOP_SIGNAL else SESSION_END_STOPPED
    result = u.get("result") or ""
    if result == SESSION_TIMEOUT_RESULT:
        return SESSION_END_WALL_CAP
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


def _dev_session(c, d, f, args, workers: dict[str, str] | None = None) -> dict:
    """One dev session in its job worktree, with the write guard env; the route of its dispatch
    (route_of) picks the provider. `workers` is the test worker cap of its step."""
    role, tier = route_of(d)
    u = session_mod.session_of(c)(
        args,
        session_cwd(c, d),
        done_file=f,
        env_extra={
            **scratch_env(c),
            **(workers or {}),
            ENV_AGENT_KIND: d["agent"],
            ENV_REPORT_FILE: os.path.abspath(f),
            **guard_env(c, d),
            **output_env(c, d),
        },
        pgid_file=os.path.join(c.w, PGID_FILE_NAME),
        role=role,
        tier=tier,
    )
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
                **reviewer_env(c),
                ENV_AGENT_KIND: d["agent"],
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


def run_one(c, d, workers: dict[str, str] | None = None) -> tuple[dict, dict, dict]:
    """Run dispatch D to its report. `workers` is the test worker cap of the step (run_slots gives each start its share of the host CPUs); None means no cap."""
    workers = workers or {}
    f = work_path(c.w, f"report-{d['id']}.md", create=True)
    reset_failed = False
    if d["agent"] == "script":
        u = run_script(d["prompt"], c.dir, timeout=script_step_limit(project(c.dir)), step=dispatch_task(c, d), stage_dir=c.w, env_extra=workers)
    else:
        turns = _auditor_turns(c, d) if d["agent"] in AUDITORS else None
        dev_dirs = (
            (os.path.join(c.dir, WORK_DIR),) if d["agent"] in WORKTREE_CWD_AGENTS else ()
        )  # dev reads the stage reports and scratch under the project .work
        args = claude.claude_args(
            d["agent"], d["model"], d.get("effort"), d["prompt"], run_dir=c.dir, max_turns=turns, scratch=scratch_env(c)[ENV_SCRATCH_DIR], add_dirs=dev_dirs
        )
        if d["agent"] != REVIEWER:  # dev runs in its job worktree with the write guard env; the read-only roles keep the project dir
            u = _dev_session(c, d, f, args, workers)
        else:
            u, reset_failed = _review_session(c, d, f, args, workers)
    if _driver_stopped(u):  # the driver is stopping: the session has no answer, so the report is not written
        _session_end(c, d, u)
        wip_commit(c.dir, c.stage, {**d, "task": dispatch_task(c, d)})  # a cut keeps the worktree's work: WIP commit on the job branch
        return d, u, {}
    if not read_text(f).strip():  # the session ended with no report: its work in progress goes to the job branch before the next try
        wip_commit(c.dir, c.stage, {**d, "task": dispatch_task(c, d)})
        if u.get("error"):  # a failed session that wrote no report: log why it ended
            _session_end(c, d, u)
        write_text(f, u["result"])
    elif reset_failed:  # the reviewer already wrote a report: the failed reset still decides the verdict, its text stays below
        write_text(f, u["result"] + "\n\n" + read_text(f))
    if d["agent"] in AUDITORS:
        save_audit_reply(c.w, dispatch_task(c, d), u["result"])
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
    """-> the worker count of the step pool: the task cap (MAX_PARALLEL_TASKS_KEY); the decision keeps the task steps within it."""
    return int(project(c.dir).get(MAX_PARALLEL_TASKS_KEY) or MAX_PARALLEL_TASKS_DEFAULT)


def _record_step(c, tasks: dict, out) -> None:
    """Record one finished step: its session line, with the task type of its task file."""
    d, u, rep = out
    tid = tasks.get(d["id"], "")
    tt = task_type_field(c.dir, c.stage, tid) if tid else ""
    row = {**u, "task_type": tt} if tt else u  # the Type header of the task file; absent when the file has none
    metrics.session_line(c, d["id"], d["agent"], d["model"], row, rep.get("verdict", ""), tid, rep.get("why", ""))


def _mark_running(c, ds) -> None:
    """Write the ids of the steps DS as in flight (the decision waits for them); none clears the file."""
    ids = [d["id"] for d in ds]
    if ids:
        util.write_live_dispatch_ids(c.w, ids)
    else:
        util.clear_live_dispatch_ids(c.w)


def run_slots(c, ask, admit, *, pool=None, wait=futures_wait, clock=time.time) -> dict:
    """The slot loop, on the main thread (the stop handler installs here): ask for the next decision,
    start its dispatches in the pool, wait for the first step to finish, record it, ask again.
    A start gets the test worker share of the steps running when it starts, itself included (gate_workers.env).
    `admit(d)` -> a 'limit: ...' message refuses a start: nothing new starts, the running steps end,
    and {"action": "limit", "message": msg} comes back.
    With no step running, a decision that is not a dispatch comes back as it is (done, ask_main, wait).
    `pool`, `wait` and `clock` are injectable: a test or replay runs on a virtual clock."""
    tasks = c.tasks()
    own = pool is None
    if own:
        pool = ThreadPoolExecutor(max_workers=_pool_size(c))
    running: dict = {}  # pool future -> dispatch
    limit = None
    t0 = clock()
    with claude.kill_on_signal():
        try:
            while True:
                act = {"action": "wait"} if limit else ask()
                if limit is None and act.get("action") == "dispatch":
                    for d in act["dispatches"]:
                        limit = admit(d)
                        if limit:
                            break
                        _mark_running(c, [*running.values(), d])  # in flight before its thread starts
                        running[pool.submit(safe_run_one, c, d, gate_workers.env(len(running) + 1))] = d
                if not running:
                    if limit:
                        return {"action": "limit", "message": limit}
                    if act.get("action") == "dispatch":  # an empty decision starts nothing: ask again
                        continue
                    return act
                done, _ = wait(list(running), return_when=FIRST_COMPLETED)
                for f in done:
                    _record_step(c, tasks, _step_result(running.pop(f), f))
                _mark_running(c, running.values())
        finally:
            util.clear_live_dispatch_ids(c.w)
            if own:
                pool.shutdown(wait=True)
            metrics.wave_line(c, clock() - t0)
