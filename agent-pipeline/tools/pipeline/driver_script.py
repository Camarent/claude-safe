"""No-model script steps of the wave driver: run_script runs one tools/ command with a limit, a heartbeat while it runs, and a report of its output (cut from the middle past SCRIPT_OUTPUT_MAX).

Split from driver so driver stays under the module size limit; driver re-exports the names its callers use."""

import math
import os
import re
import shlex
import subprocess
import sys
import time

from . import claude, slow_suite, util
from .configuration import (
    ACCEPTANCE_STEP,
    BLOCKED,
    ENV_SCRIPT_TIMEOUT,
    ENV_SLOW_LOG,
    ENV_SLOW_STEP,
    GATE_STEP_CEILINGS,
    GATE_STEP_SCRIPTS,
    SCRIPT_OUTPUT_MAX,
    STEP_COMMAND_LIMITS,
    TOOLS_DIR,
    UX_BUILD_TIMEOUT_S,
    UX_RUN_SCRIPT,
    VERDICT_PREFIX,
    setting_key,
)
from .pr_checks import checks_timeout

SCRIPT_PREFIX = f"python3 -I {TOOLS_DIR}/"
# the VERDICT line and the reason line under it
VERDICT_LINES_RE = re.compile(rf"^[ \t]*{re.escape(VERDICT_PREFIX.strip())}[^\n]*\n?(?P<reason>[^\n]+\n?)?", re.M)
REASON_SHARE = 0.5  # most of SCRIPT_OUTPUT_MAX a reason line may take to be kept whole: a longer one is cut like the rest of the text, its tail wins
SCRIPT_ELIDED = "...\n"  # marks the part of a script step's output cut from the middle (_report_text)


def script_timeout() -> float:
    """Seconds one script step may run: env ORCH_SCRIPT_TIMEOUT, else SCRIPT_TIMEOUT_S."""
    return util.script_timeout()


def _step_ceiling(cmd, workspace=None) -> tuple[float, str]:
    """-> (seconds one command of the script step CMD may run, the tool_settings key that sets them): the script limit, or the step's own command limit
    (STEP_COMMAND_LIMITS, for ux_run with its build and start) when that is longer. Env ORCH_SCRIPT_TIMEOUT wins; the key is then ""."""
    if ENV_SCRIPT_TIMEOUT in os.environ:
        return util.script_timeout(workspace=workspace), ""
    limits = [(float(util.tool_setting("SCRIPT_TIMEOUT_S", workspace)), "SCRIPT_TIMEOUT_S")]
    for script in map(os.path.basename, cmd.split()):
        if name := STEP_COMMAND_LIMITS.get(script):
            room = _ux_start_s(workspace) if script == UX_RUN_SCRIPT else 0
            limits.append((float(util.tool_setting(name, workspace)) + room, name))
    seconds, name = max(limits, key=lambda row: row[0])
    return seconds, setting_key(name)


def _ux_start_s(workspace) -> float:
    """-> the seconds ux_run may use before its screenshots: the build, then one probe and one second of sleep per poll of the served url."""
    return UX_BUILD_TIMEOUT_S + util.tool_setting("UX_WAIT_UP_S", workspace) * (util.tool_setting("UX_PROBE_TIMEOUT_S", workspace) + 1)


def script_step_limit(cfg, cmd="", workspace=None) -> float:
    """Driver limit of one script step: the script limit plus the PR checks wait, so a PR step reports pending checks before the driver kills it.
    A step of CMD that runs test or gate commands (GATE_STEP_SCRIPTS) holds GATE_STEP_CEILINGS command limits (_step_ceiling)."""
    gate = any(os.path.basename(word) in GATE_STEP_SCRIPTS for word in cmd.split())
    return _step_ceiling(cmd, workspace)[0] * (GATE_STEP_CEILINGS if gate else 1) + checks_timeout(cfg)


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


def _slow_env(step, stage_dir) -> dict[str, str]:
    """-> the env that tells a step's commands where a slow passed run is recorded ({} with no stage)."""
    if not stage_dir:
        return {}
    return {ENV_SLOW_LOG: os.path.abspath(slow_suite.log_path(stage_dir)), ENV_SLOW_STEP: step or ""}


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
                env={**util.limit_env(cwd), **os.environ, **_slow_env(step, stage_dir), **(env_extra or {})},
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
            slow_suite.record(stage_dir, os.path.basename(os.path.abspath(cwd)), step, seconds, limit, _step_ceiling(cmd, cwd)[1])
            return dict(
                claude.usage({}),
                seconds=round(seconds),
                error=True,
                result=f"{VERDICT_PREFIX}{BLOCKED}\nwave: {slow_suite.REASON}: {limit:.0f}s limit: {cmd[:80]}",
            )
        source = _step_ceiling(cmd, cwd)[1] or ENV_SCRIPT_TIMEOUT
        return dict(
            claude.usage({}),
            seconds=round(seconds),
            error=True,
            result=f"{VERDICT_PREFIX}FAIL\nwave: script timed out after {limit:.0f}s: {cmd[:80]} (limit from {source})",
        )
    except (OSError, ValueError, OverflowError) as e:  # unparsable command, missing cwd or binary, a non-finite limit: an error result, the driver goes on
        return dict(claude.usage({}), seconds=round(time.time() - t0), error=True, result=f"{VERDICT_PREFIX}FAIL\nwave: script could not run: {e}")
    out = _report_text(r.stdout, r.stderr)
    return dict(claude.usage({}), seconds=round(time.time() - t0), error=bool(r.returncode), result=out)


def _report_text(stdout: str, stderr: str) -> str:
    """-> the report of a script step: stdout then stderr, at most SCRIPT_OUTPUT_MAX chars. The first VERDICT line of stdout, wherever it stands, and the reason line under it (up to REASON_SHARE) are kept first, then the tail of the stdout text; the stderr progress lines fill what is left, so neither a long log nor a long poll pushes the verdict or the reason out."""
    out = stdout + stderr
    if len(out) <= SCRIPT_OUTPUT_MAX:
        return out
    head, rest = "", stdout
    if found := VERDICT_LINES_RE.search(stdout):
        long_reason = len(found["reason"] or "") > SCRIPT_OUTPUT_MAX * REASON_SHARE
        end = found.start("reason") if long_reason else found.end()
        most = max(0, SCRIPT_OUTPUT_MAX - len(SCRIPT_ELIDED) - 1)  # a VERDICT line that is itself too long is cut
        head = stdout[found.start() : end].removesuffix("\n")[:most] + "\n"
        rest = stdout[: found.start()] + stdout[end:]
    room = max(0, SCRIPT_OUTPUT_MAX - len(head) - len(SCRIPT_ELIDED))
    if len(rest) >= room:  # the stdout text alone fills the room: its tail wins
        return head + SCRIPT_ELIDED + _tail(rest, room)
    return head + rest + SCRIPT_ELIDED + _tail(stderr, room - len(rest))


def _tail(text: str, count: int) -> str:
    """-> the last COUNT chars of TEXT; none for a count of zero or less."""
    return text[max(0, len(text) - count) :] if count > 0 else ""
