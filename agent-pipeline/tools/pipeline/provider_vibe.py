"""provider_vibe: one Mistral Vibe run for a role, reduced to the claude.usage result shape.

run(route, prompt, cwd, timeout, env_extra, agent_tools) starts the vibe command headless: the route limits, the enabled tools and
the add-dirs of vibe_guard, and the job config that vibe_guard.confine writes (VIBE_HOME points at its dir). Transient failures (HTTP 429,
5xx, a network drop) retry VIBE_RETRIES times, VIBE_BACKOFF_S apart. At most VIBE_MAX_PARALLEL vibe runs go at once.
No credential is read, passed or logged here: vibe takes the API key from its own environment, and a run on the browser sign-in gets its
short-lived token through the option sign_in (vibe_sign_in.kept).

clean_failure True: the run failed with no work to judge (crash, retries spent, no export, config error); the caller may fall back.
A time limit (exit 3, stopped 'time_limit') and a diff violation are not clean: the gates judge the work, not the exit code.
"""

import collections
import contextlib
import functools
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field

from . import gitx, prices, vibe_guard, vibe_log, vibe_sign_in, vibe_thinking
from .agent_sandbox import Box, Start, output_files, report_files, starter, unboxed
from .configuration import (
    BRIEF_TURNS_RE,
    ENV_AGENT_KIND,
    ENV_REPORT_FILE,
    ENV_SCRATCH_DIR,
    PROVIDER_API_HOSTS,
    VIBE_BACKOFF_S,
    VIBE_BLOCKED_MARK,
    VIBE_CMD,
    VIBE_ENV_ALLOW,
    VIBE_FAILURE_TURN_CAP,
    VIBE_MAX_DENIALS,
    VIBE_MAX_PARALLEL,
    VIBE_NO_VERDICT_NOTE,
    VIBE_NO_VERDICT_RETRIES,
    VIBE_PROVIDER,
    VIBE_REPORT_ONLY_CAP_S,
    VIBE_REPORT_ONLY_NOTE,
    VIBE_RETRIES,
    VIBE_TIME_CAP_S,
    VIBE_TURN_CAP_MARK,
    VIBE_USAGE_LIMIT_MARK,
    VIBE_USAGE_LIMIT_RE,
)
from .configuration.handoff import TASK_TEXT_MARK
from .configuration.vibe_sign_in import SIGN_IN_ENV, SIGN_IN_FAILED_MARK, SIGN_IN_UNBOXED
from .report_input import start_clean
from .secret_mask import masked
from .verdicts import has_bold_verdict_line
from .vibe_journal import ERROR_MAX, with_journal
from .vibe_prompt import work_dirs

PROMPT_FILE_NAME = "prompt.txt"  # the prompt file of one run, inside its temp output dir
TIME_LIMIT_EXIT = 3  # vibe exit code of a session that hit its time limit
TRANSIENT_RE = re.compile(r"\b(429|5\d\d)\b|rate.?limit|network|connection (?:reset|refused|error|aborted|dropped)", re.IGNORECASE)
LP_CALL_RE = re.compile(r"^\s*lp\s+(?:nav|find)\b")
USAGE_LIMIT = "usage_limit"  # the failure kind of a plan that is used up: provider_pause.py skips the provider for a while
FAIL_KIND_PREFIXES = (  # (error text prefix, failure kind): the first match names why a clean failure failed; see failure_kind
    (VIBE_BLOCKED_MARK, "blocked"),
    (VIBE_TURN_CAP_MARK, VIBE_FAILURE_TURN_CAP),
    (VIBE_USAGE_LIMIT_MARK, USAGE_LIMIT),
    ("vibe config:", "config"),
    (SIGN_IN_FAILED_MARK, "sign_in"),
    ("vibe timed out", "cap_timeout"),
    ("vibe did not start", "no_start"),
    ("vibe transient failure", "transient"),
    ("vibe wrote no export", "no_export"),
    ("vibe report has no VERDICT line", "no_verdict"),
    ("BLOCKED:", "diff_violation"),
)
FAIL_KIND_OTHER = "crash"  # a non-zero exit with stderr text that no prefix names
SLOTS = threading.BoundedSemaphore(VIBE_MAX_PARALLEL)  # vibe runs at once, process-wide


def _work_root(read_dirs):
    """The project work dir among READ_DIRS (a read root for recursive reads only), or "" when none is one."""
    return next(iter(work_dirs(read_dirs)), "")


def _read_export(outdir):
    """-> the JSON object vibe wrote as export.json in outdir; None when missing, malformed or not an object.
    The session can write there: a link is not followed."""
    path = os.path.join(outdir, "export.json")
    if os.path.islink(path) or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            data = json.load(f)
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _vibe_env():
    """-> the parent variables a vibe run inherits: the VIBE_ENV_ALLOW names that are set; the rest of os.environ is withheld."""
    return {k: os.environ[k] for k in VIBE_ENV_ALLOW if k in os.environ}


@dataclass(frozen=True, slots=True)
class VibeOptions:
    """The keyword options of run (see run): shape is the claude.usage of the caller; the rest default as in run. Any other keyword raises TypeError."""

    shape: Callable
    base: str | None = None
    allowed_paths: tuple = ()
    allow_claude: bool = False
    vibe_cmd: Sequence[str] | None = None
    sleep: Callable = time.sleep
    read_dirs: tuple = ()
    clock: Callable = time.monotonic
    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)  # the environment the sandbox start is read from, under the run's own
    sandbox: Callable[[Box], AbstractContextManager[Start]] | None = None  # agent_sandbox.entered; None: no sandbox, the text guard bounds the session
    sign_in: Callable[..., AbstractContextManager[vibe_sign_in.Token | None]] | None = None  # vibe_sign_in.kept; None: the run knows only the API key


def _grants(agent_tools, read_dirs) -> list[str]:
    """-> the vibe options that enable the tools of the agent and add the folders it may read."""
    tools = [x for t in vibe_guard.enabled_tools(agent_tools) for x in ("--enabled-tools", t)]
    return [*tools, *(x for d in (*vibe_guard.add_dirs(), *read_dirs) for x in ("--add-dir", d))]


def _run_once(cmd, route, prompt, cwd, timeout, env, grants, started=unboxed):
    """One vibe process -> {rc, err, export, seconds}; rc None when it timed out or did not start. The output dir goes with the call.
    The prompt goes in a file in the output dir (--prompt-file), not on the command line. GRANTS: the options that name the tools and folders (_grants).
    started(outdir): the context that gives the words in front of the command (the sandbox)."""
    with tempfile.TemporaryDirectory(prefix="vibe-run-") as outdir:
        prompt_path = os.path.join(outdir, PROMPT_FILE_NAME)
        with open(prompt_path, "w", encoding="utf-8") as f:
            f.write(prompt)
        argv = [
            *cmd,
            "--prompt-file",
            prompt_path,
            "--output",
            "json",
            "--output-dir",
            outdir,
            "--model",
            route["model"],
            *(("--thinking", level) if (level := vibe_thinking.sent_thinking(route["model"], route["reasoning"])) else ()),
            "--max-turns",
            str(route["max_turns"]),
            "--time-limit",
            str(route["time_limit"]),
            "--workdir",
            cwd,
            *grants,
        ]
        start = time.monotonic()
        rc, err, journal = None, "", ""
        try:
            with SLOTS, started(outdir) as start_with:
                proc = subprocess.run(
                    [*start_with.words, *argv],
                    cwd=cwd,
                    env=env,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=timeout,
                    check=False,
                    pass_fds=start_with.fds,
                )
            rc, err = proc.returncode, proc.stderr or ""
            journal = proc.stdout or ""
        except subprocess.TimeoutExpired:
            err = "vibe timed out"
        except OSError as e:
            err = f"vibe did not start: {e}"
        except RuntimeError as e:  # the sandbox could not be built, or the session left a branch that is not taken over
            rc, err = None, f"vibe sandbox: {e}"
        # before anything is cut: a token cut in two has no form to find
        err, journal, export = vibe_sign_in.redacted((err, journal, _read_export(outdir)))
        return {"rc": rc, "err": err, "export": with_journal(export, journal), "seconds": round(time.monotonic() - start, 3)}


def _usage_limit(res) -> str:
    """-> the error of a run that ended because the usage of the plan is used up (VIBE_USAGE_LIMIT_RE), "" for any other. Vibe ends such a run with
    a non-zero exit code and the text on stderr. Secrets are masked before the text is cut."""
    ended = res["rc"] not in (None, 0, TIME_LIMIT_EXIT) or (res["rc"] == 0 and not (res["export"] or {}).get("result"))
    if not ended or not re.search(VIBE_USAGE_LIMIT_RE, res["err"], re.IGNORECASE):
        return ""
    text = masked(res["err"])
    found = re.search(VIBE_USAGE_LIMIT_RE, text, re.IGNORECASE)
    start = max(found.start() - ERROR_MAX // 2, 0) if found else 0
    return f"{VIBE_USAGE_LIMIT_MARK} {text[start:][:ERROR_MAX].strip()}"


def _is_transient(res):
    """True for a failure a retry may fix: a non-time-limit exit whose stderr names HTTP 429, a 5xx or a network drop, and no used-up plan."""
    return not _usage_limit(res) and res["rc"] not in (None, 0, TIME_LIMIT_EXIT) and bool(TRANSIENT_RE.search(res["err"]))


def failure_kind(error) -> str:
    """-> the failure kind of a vibe run's ERROR text: the FAIL_KIND_PREFIXES name that it starts with, FAIL_KIND_OTHER for any other text, '' for no error."""
    text = str(error or "")
    if not text:
        return ""
    return next((kind for prefix, kind in FAIL_KIND_PREFIXES if text.startswith(prefix)), FAIL_KIND_OTHER)


def _steps(export):
    """-> the steps a vibe run took: the export's steps count, else its tool call rows."""
    return export.get("steps", len([c for c in export.get("tool_calls", []) if isinstance(c, dict)]))


def _result(route, export, seconds, error, clean, stopped, shape):
    """-> the usage dict of a vibe run (SHAPE: the claude.usage of the caller, see run), plus provider, model, lp_calls and clean_failure; error and stopped are text."""
    usage = export.get("usage") if isinstance(export.get("usage"), dict) else {}
    calls = [c for c in export.get("tool_calls", []) if isinstance(c, dict)]
    cached = usage.get("cached_input_tokens", usage.get("cached_tokens", 0))  # the real export names it cached_input_tokens
    claude_res = {
        "num_turns": _steps(export),
        "usage": {
            "input_tokens": max(usage.get("input_tokens", 0) - cached, 0),
            "output_tokens": usage.get("output_tokens", 0),
            "cache_read_input_tokens": cached,
            "cache_creation_input_tokens": 0,
        },
        "total_cost_usd": prices.vibe_cost(route["model"], usage),
        "duration_ms": seconds * 1000,
        "result": str(export.get("result") or ""),
        "is_error": bool(error),
        "permission_denials": [
            {"tool_name": str(c.get("tool", "?")), "tool_input": {"command": str(c.get("command", ""))}, "reason": str(c.get("why", ""))}
            for c in calls
            if c.get("status") == "denied"
        ],
    }
    out = shape(claude_res)
    out.update(
        error=error,
        stopped=stopped,
        tools=dict(collections.Counter(str(c.get("tool", "?")) for c in calls)),
        provider=VIBE_PROVIDER,
        model=route["model"],
        lp_calls=sum(1 for c in calls if LP_CALL_RE.search(str(c.get("command", "")))),
        clean_failure=clean,
        failure_kind=failure_kind(error),
        denial_count=len(claude_res["permission_denials"]),
    )
    return out


def _with_retries(attempt, retries, backoff, sleep, cap, clock):
    """Call attempt(timeout) once, then again up to retries times while the failure is transient, backoff seconds apart -> the last attempt
    with seconds summed over all of them. cap: the seconds the whole run may take (attempts and backoff, counted by clock from the start).
    Each attempt gets the time left; no retry starts when the time left does not cover its backoff and a further attempt."""
    deadline = clock() + cap
    res = attempt(cap)
    seconds = res["seconds"]
    for _ in range(retries):
        if not _is_transient(res):
            break
        if deadline - clock() <= backoff:
            break
        sleep(backoff)
        res = attempt(max(deadline - clock(), 0.0))
        seconds += res["seconds"]
    return {**res, "seconds": seconds}


def _failed_run(route, res, retries, shape):
    """The clean-failure _result for a last attempt RES that produced no export (transient, crash, no export), else None."""
    seconds, rc, export = res["seconds"], res["rc"], res["export"]
    err = masked(res["err"])[:ERROR_MAX]  # it goes into the log, and into the prompt of the session that follows
    if limit := _usage_limit(res):
        return _result(route, {}, seconds, limit, True, "", shape)
    if _is_transient(res):
        return _result(route, {}, seconds, f"vibe transient failure after {retries} retries: {err}", True, "", shape)
    if rc is None or rc not in (0, TIME_LIMIT_EXIT):
        return _result(route, {}, seconds, err or f"vibe rc={rc}", True, "", shape)
    if rc == 0 and export is None:
        return _result(route, {}, seconds, "vibe wrote no export", True, "", shape)
    return None


def _report_text(path):
    """The text of the report file PATH the run wrote; "" when it is missing or unreadable."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _head(cwd) -> str:
    """The commit HEAD of the repo at CWD; "" when CWD is no git repo (then no commit can count as made)."""
    return gitx.try_text(cwd, "rev-parse", "HEAD").strip()


def _rerun_plan(cwd, head_before, prompt, left):
    """The re-run of a no-verdict session: (prompt, cap, range). HEAD moved since HEAD_BEFORE (the session committed work): the report-only note with the commit range in front and the shorter report-only cap; HEAD unchanged: the old no-verdict note and the cap left. range is "" when HEAD did not move."""
    head_now = _head(cwd)
    if head_now == head_before:
        return f"{prompt}\n\n{VIBE_NO_VERDICT_NOTE}", left, ""
    report_only_range = f"{head_before}..{head_now}"
    return f"{VIBE_REPORT_ONLY_NOTE.format(range=report_only_range)}\n\n{prompt}", min(left, VIBE_REPORT_ONLY_CAP_S), report_only_range


def _no_verdict_reruns(out, spent, cap, plan_of, rerun_of, outcome_of):
    """Re-runs a session that ended with no VERDICT line on vibe, within the time cap left, up to VIBE_NO_VERDICT_RETRIES times. SPENT: the seconds the first attempt took.
    plan_of(left) -> (prompt, cap, range) is the re-run plan (_rerun_plan with the caller's HEAD and prompt bound). rerun_of(text, cap) runs one attempt; outcome_of(res) builds the outcome. A re-run after a commit (HEAD moved) that still gives no report sets report_only_range on the outcome: the claude fallback gets the same note."""
    report_only_range = ""
    # a session that ends with no VERDICT line in its report gets a re-run on vibe, within the time cap left; a second miss falls back.
    for _ in range(VIBE_NO_VERDICT_RETRIES):
        left = cap - spent
        if failure_kind(out["error"]) != "no_verdict" or left <= 0:
            break
        rerun_prompt, rerun_cap, range_now = plan_of(left)
        report_only_range = range_now or report_only_range
        rerun = rerun_of(rerun_prompt, rerun_cap)
        spent += rerun["seconds"]
        out = outcome_of({**rerun, "seconds": spent})
    if report_only_range and failure_kind(out["error"]) == "no_verdict":
        out = {**out, "report_only_range": report_only_range}
    return out


def _confine_for(cwd, home, env_extra, read_dirs, sandboxed=False, signed_in=False, turns=0):
    """The confine config of one run (vibe_guard.confine): the private Vibe home file of the job, scratch dir, report and output
    paths from env_extra; TURNS: the turn cap it warns of."""
    return vibe_guard.confine(
        cwd,
        home,
        (env_extra or {}).get(ENV_SCRATCH_DIR),
        VIBE_MAX_DENIALS,
        VIBE_BLOCKED_MARK,
        vibe_guard.OwnReport(
            path=(env_extra or {}).get(ENV_REPORT_FILE, ""),
            agent=(env_extra or {}).get(ENV_AGENT_KIND, ""),
            sandboxed=sandboxed,
            turns=turns,
            signed_in=signed_in,
        ),
        _work_root(read_dirs),
        output_files(env_extra),
    )


def _early_result(route, res, export, answer, shape):
    """-> the _result of a run that ends before the report check, or None: the stop hook's BLOCKED mark, the turn cap or an empty reply."""
    seconds, rc = res["seconds"], res["rc"]
    if answer.startswith(VIBE_BLOCKED_MARK):  # the stop hook ended the run: calls waited for an approval a headless run cannot give; the role reruns on claude
        return _result(route, export, seconds, answer, True, "", shape)
    capped = _steps(export) >= route["max_turns"]
    # no answer to report, so the role reruns on claude; a run that took all its turns was ended by the turn cap,
    # also when vibe gives the exit code of a time limit
    if (rc == 0 and not answer) or (rc == TIME_LIMIT_EXIT and capped):
        why = f"the turn cap of {route['max_turns']} turns" if capped else "an empty reply"
        return _result(route, export, seconds, f"{VIBE_TURN_CAP_MARK} ({why})", True, "", shape)
    return None


def _report_failure(route, res, export, report_path, shape):
    """-> the _result of a run whose report file is missing, a stub or has no VERDICT line, or None. A time limit keeps its own signal."""
    rc = res["rc"]
    if not report_path or rc == TIME_LIMIT_EXIT:  # the report file is the verdict: a time limit keeps its own signal
        return None
    report = _report_text(report_path)
    if has_bold_verdict_line(report):
        return None
    return _result(route, export, res["seconds"], f"vibe report has no VERDICT line: {masked(report)[:ERROR_MAX] or 'no report file'}", True, "", shape)


def _outcome(route, res, retries, cwd, opts, report_path=None):
    """Classify the last attempt RES -> the _result dict: transient, crash, no export, diff violation, time limit or success.
    opts: the VibeOptions of the run (shape, base, allowed_paths, allow_claude).
    report_path: the report file the run had to write; its VERDICT line decides. Without it the reply text decides."""
    shape = opts.shape
    failed = _failed_run(route, res, retries, shape)
    if failed is not None:
        return failed
    seconds, rc, export = res["seconds"], res["rc"], res["export"]
    export = export or {}
    answer = str(export.get("result") or "").strip()
    early = _early_result(route, res, export, answer, shape)
    if early is not None:
        return early
    report = _report_failure(route, res, export, report_path, shape)
    if report is not None:
        return report
    if opts.base is not None:
        bad = vibe_guard.diff_check(cwd, opts.base, opts.allowed_paths, opts.allow_claude)
        if bad:
            return _result(route, export, seconds, "BLOCKED: " + "; ".join(bad), False, "", shape)
    return _result(route, export, seconds, "", False, "time_limit" if rc == TIME_LIMIT_EXIT else "", shape)


def _turn_capped(route, prompt):
    """-> ROUTE with max_turns cut to the brief's `turns <= N` line in PROMPT when N is smaller (the route row is the ceiling, the brief budget the cap)."""
    own = prompt.split(TASK_TEXT_MARK, 1)[0]  # the turn budget inside a task file is the planner's estimate, no limit of the session
    found = re.search(BRIEF_TURNS_RE, own, re.MULTILINE)
    if found is None or int(found.group(1)) >= route["max_turns"]:
        return route
    return {**route, "max_turns": int(found.group(1))}


def run(route, prompt, cwd, timeout, env_extra, agent_tools, **options):
    """One vibe run for ROUTE -> the usage dict plus provider, model, lp_calls, clean_failure.
    A caller that gives no job scratch dir (the plan, plan-review and fix-plan sessions have no stage scratch)
    runs in a private temporary one that is removed afterwards.
    The keyword options are the fields of VibeOptions (shape is required; an unknown keyword raises TypeError)."""
    route = _turn_capped(route, prompt)
    opts = VibeOptions(**options)
    if (env_extra or {}).get(ENV_SCRATCH_DIR) or os.environ.get(ENV_SCRATCH_DIR):
        return _run_in(route, prompt, cwd, timeout, env_extra, agent_tools, opts)
    with tempfile.TemporaryDirectory(prefix="vibe-scratch-") as own:
        env = {**(env_extra or {}), ENV_SCRATCH_DIR: own}
        return _run_in(route, prompt, cwd, timeout, env, agent_tools, opts)


def _run_in(route, prompt, cwd, timeout, env_extra, agent_tools, opts):
    """One vibe run for ROUTE with the scratch dir in env_extra or the process environment. OPTS: the VibeOptions of the run (see run).
    shape: the claude.usage of the caller (session.py session passes it); this module does not import claude, which imports it.
    base: the git base the job diff is checked against (vibe_guard.diff_check); None skips the check. vibe_cmd: the command, split (default VIBE_CMD).
    sleep, clock: the wait between retries and the clock the time cap counts by (injected by tests)."""
    shape, read_dirs = opts.shape, opts.read_dirs
    cmd = tuple(opts.vibe_cmd) if opts.vibe_cmd is not None else tuple(VIBE_CMD.split())
    home = os.path.expanduser("~")
    signed_in = vibe_sign_in.uses_sign_in(home)
    if signed_in and opts.sandbox is None:  # the refresh token in the home folder would be open to it, whoever calls
        return _result(route, {}, 0.0, f"{SIGN_IN_FAILED_MARK} {SIGN_IN_UNBOXED}", True, "", shape)
    signed_in = signed_in and opts.sign_in is not None
    try:
        config = _confine_for(cwd, home, env_extra, read_dirs, opts.sandbox is not None, signed_in, route["max_turns"])
    except (OSError, ValueError) as e:
        return _result(route, {}, 0.0, f"vibe config: {e}", True, "", shape)
    session_home = os.path.dirname(config)  # the private Vibe home of this run: config, hooks and the logs of the hooks
    env = {**_vibe_env(), vibe_guard.VIBE_HOME_ENV: session_home, **(SIGN_IN_ENV if signed_in else {}), **(env_extra or {})}
    reads = (read_dirs, vibe_guard.read_only_files(session_home, home, signed_in))
    own, hosts = (session_home, vibe_log.HOOK_LOGS), PROVIDER_API_HOSTS[VIBE_PROVIDER]
    started = starter(opts.sandbox, cmd, cwd, {**opts.environ, **env}, home, reads, own, hosts)
    vibe_thinking.tell(route)
    attempt_for = functools.partial(_attempt_for, cmd, route, cwd, env, _grants(agent_tools, read_dirs), started, env_extra)
    try:
        with opts.sign_in(cmd, home, session_home) if opts.sign_in and signed_in else contextlib.nullcontext() as token:
            out = _session(route, prompt, cwd, min(timeout, VIBE_TIME_CAP_S), env_extra, opts, attempt_for)
            expired = token.error() if token else ""
        if expired and out["clean_failure"]:
            out = {**out, "error": f"{expired} ({out['error']})", "failure_kind": failure_kind(expired)}
        # the refused calls of the run in full, read before the home goes
        return vibe_sign_in.redacted({**out, "refused": vibe_log.refused_calls(session_home)})
    except vibe_sign_in.SignInError as e:
        return _result(route, {}, 0.0, vibe_sign_in.failure(e), True, "", shape)
    finally:
        vibe_guard.remove_home(session_home)


def _attempt_for(cmd, route, cwd, env, grants, started, env_extra, text):
    """-> the function that runs one vibe process with the prompt TEXT for at most the seconds it is given.
    No token stays in the reports and the listed outputs it wrote; what the sandbox brings out is clean already (agent_sandbox)."""

    def attempt(seconds):
        start_clean(env_extra)
        begun = time.time()
        try:
            return {**_run_once(cmd, route, text, cwd, seconds, env=env, grants=grants, started=started), "started": begun}
        finally:
            for path in (*report_files(env_extra), *output_files(env_extra)):
                vibe_sign_in.redact_file(path)

    return attempt


def _session(route, prompt, cwd, cap, env_extra, opts, attempt_for):
    """The attempts of one run -> its usage dict. CAP: the seconds all attempts and backoffs may take: a run past it is killed (a timeout reruns on
    claude); it is in the result as cap_s, to compare with its seconds. attempt_for(text): see _attempt_for."""

    def rerun_of(text, rerun_cap):
        return _with_retries(attempt_for(text), VIBE_RETRIES, VIBE_BACKOFF_S, opts.sleep, rerun_cap, opts.clock)

    def outcome_of(res):
        return {**_outcome(route, res, VIBE_RETRIES, cwd, opts, (env_extra or {}).get(ENV_REPORT_FILE, "")), "started": res["started"]}

    head_before = _head(cwd)
    res = rerun_of(prompt, cap)
    plan_of = functools.partial(_rerun_plan, cwd, head_before, prompt)
    return {**_no_verdict_reruns(outcome_of(res), res["seconds"], cap, plan_of, rerun_of, outcome_of), "cap_s": cap}
