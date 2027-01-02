"""The pr-ready flow: the local gates and the CI wait of a stage PR run beside each other; the PR is marked ready only after the gates are green."""

import os
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from subprocess import CompletedProcess
from typing import Any

from . import pr_base
from .ci_logs import red_logs
from .configuration import GH_CHECKS_PENDING_RC, METRICS_LOG, WORK_DIR, all_gates_of, final_gates_on_ci
from .configuration.pr_gates import CHECK_RUNS_FALLBACK_NOTE, CI_FAILED_TESTS, CI_RED_PREFIX
from .pr_base import BlockedError
from .pr_checkruns import CiReadError
from .pr_checks import (
    CI_OFF_NOTE,
    CiRedError,
    FindingsFoundError,
    FindingsRun,
    checks_timeout,
    ci_judges,
    ci_off,
    failing,
    findings_gate,
    gates_gate,
    no_checks,
    pr_checks,
)
from .pr_wait import SystemClock, head_pushed

CONCURRENT_STEPS = 2  # the local gates and the CI wait: one worker each


def _outcome(future: Future) -> tuple[Any, BaseException | None]:
    """-> (result, error): the return value of the finished call, or the exception it raised; the other one is None."""
    err = future.exception()  # waits until the call has finished
    return (None, err) if err is not None else (future.result(), None)


def draft_checks(repo, cfg, br, clock=SystemClock) -> CompletedProcess:
    """-> the checks of the draft PR BR, waited for up to checks_timeout(cfg), on the head the push reached (head_pushed);
    raises Blocked naming the still running checks when the wait ends."""
    limit = int(checks_timeout(cfg))
    sha = head_pushed(repo, br, limit, clock)
    try:
        return pr_checks(repo, cfg, br, limit, clock=clock, sha=sha)
    except CiReadError:
        raise
    except BlockedError:
        raise BlockedError(f"checks of {br} not finished after {limit}s; still running: {failing(repo, cfg, br, sha) or 'see the PR'}") from None


def _ci_part(open_and_note: Callable[[], str], repo, cfg, br):
    """-> (open note, checks): opens the draft PR, then waits for its checks. A Blocked of the wait comes back as the value, so the caller can still mark the PR ready first."""
    opened = open_and_note()
    try:
        return opened, draft_checks(repo, cfg, br)
    except BlockedError as err:
        return opened, err


def red_ci(repo, cfg, br, checks) -> CiRedError | None:
    """-> the CiRedError of CHECKS when they are red; 'no checks reported' is not red, a Blocked value is not judged here."""
    if isinstance(checks, BlockedError) or checks.returncode in (0, GH_CHECKS_PENDING_RC) or no_checks(checks):
        return None
    sha = checks.args[-1]  # the head sha _pr_checks read
    names = failing(repo, cfg, br, sha)
    tests, logs = red_logs(repo, cfg, sha)
    what = ", ".join(names) or (checks.stdout + checks.stderr).strip()[-300:]
    named = f"{CI_FAILED_TESTS}{', '.join(tests)}" if tests else ""  # on the first line: a report cut in the middle keeps it
    return CiRedError(f"{CI_RED_PREFIX}{br} at {sha}: {what}{named}" + (f"\n{logs}" if logs else ""))


def ci_read(repo, cfg, br) -> str:
    """-> the red CI of the pushed head of BR as the first line of red_ci and its logs, or a note that none is known. One read, no wait, never an error: the fix
    plan that follows takes a red check along, and pr-ready judges the head in any case."""
    try:
        sha = pr_base.view(repo, br, "headRefOid")
        red = red_ci(repo, cfg, br, pr_checks(repo, cfg, br, sha=sha)) if sha else None
    except BlockedError as err:
        return f"CI of {br} not read: {err}"
    return str(red) if red else f"no red CI known on {br} at {sha}"


def _ci_note(repo, cfg, br, checks) -> str:
    """-> 'checks green' (with the source when the workflow runs alone were read) or 'no checks configured'; raises the CiRedError of red checks."""
    if (red := red_ci(repo, cfg, br, checks)) is not None:
        raise red
    if checks.returncode:
        return "no checks configured"
    return f"checks green ({CHECK_RUNS_FALLBACK_NOTE})" if CHECK_RUNS_FALLBACK_NOTE in checks.stderr else "checks green"


def _with_findings(run: FindingsRun, text) -> str:
    """-> TEXT, plus the findings note when the findings gate reports new alerts (it raises FindingsFoundError on FAIL)."""
    findings = findings_gate(run)
    return f"{text}; {findings}" if findings else text


def ready_text(run: FindingsRun, *, open_and_note, mark_ready) -> str:
    """-> the pr-ready text. The local gates and the CI part (open, then the check wait) run at once; `mark_ready()` runs only after green gates.
    Raises Blocked for red gates, CiRedError for red CI (after the findings gate; FindingsFoundError before the last round
    when CI judges the final gates), and the Blocked of an unopened PR or unfinished checks."""
    repo, cfg, br = run.repo, run.cfg, run.br
    log = os.path.join(run.a_dir, WORK_DIR, run.stage, METRICS_LOG)
    if ci_off(cfg):  # no CI: the local gates are the only gates, then the PR is opened and marked ready
        gates = gates_gate(repo, cfg, br, log=log)
        opened = open_and_note()
        return _with_findings(run, f"{gates}; {opened}; {mark_ready()}; {CI_OFF_NOTE}")
    with ThreadPoolExecutor(max_workers=CONCURRENT_STEPS) as pool:
        gates_future = pool.submit(gates_gate, repo, cfg, br, log=log)
        ci_future = pool.submit(_ci_part, open_and_note, repo, cfg, br)
        gates, gate_err = _outcome(gates_future)
        ci, ci_err = _outcome(ci_future)
    if gate_err is not None:  # nothing is marked ready on a red gate
        red = red_ci(repo, cfg, br, ci[1]) if ci_err is None else None
        if red is None:
            raise gate_err
        findings_gate(run, str(red))  # new alerts (FAIL) win over both reds
        raise BlockedError(f"{red}; {gate_err}")
    if ci_err is not None:  # the PR did not open: nothing to mark ready
        raise ci_err
    opened, checks = ci
    ready = mark_ready()
    if isinstance(checks, BlockedError):
        raise checks
    if no_checks(checks):
        checks = draft_checks(repo, cfg, br)  # the checks may have started since the first read
    try:
        note = _ci_note(repo, cfg, br, checks)
    except CiRedError as red:
        findings_gate(run, str(red))
        if ci_judges(repo, cfg) and not run.final:  # CI is the final test here: its red gets a fix round, as a red final test does
            raise FindingsFoundError(str(red)) from red
        raise red
    if no_checks(checks) and final_gates_on_ci(cfg):  # never green by silence
        if not all_gates_of(cfg):
            raise BlockedError(f"CI gave no usable result for {br}, and pipeline.json has no gates to run here")
        gates = gates_gate(repo, cfg, br, everything=True, log=log)
    return _with_findings(run, f"{gates}; {opened}; {ready}; {note}")
