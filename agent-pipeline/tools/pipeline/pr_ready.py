"""The pr-ready flow: the local gates and the CI wait of a stage PR run beside each other; the PR is marked ready only after the gates are green."""

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from subprocess import CompletedProcess
from typing import Any

from .configuration.pr_gates import CHECK_RUNS_FALLBACK_NOTE
from .pr_base import Blocked
from .pr_checkruns import CiReadError
from .pr_checks import CI_OFF_NOTE, CiRed, _failing, _findings_gate, _gates_gate, _pr_checks, checks_timeout, ci_off, red_log_tails
from .pr_wait import SystemClock, head_pushed

CONCURRENT_STEPS = 2  # the local gates and the CI wait: one worker each


def _outcome(future: Future) -> tuple[Any, BaseException | None]:
    """-> (result, error): the return value of the finished call, or the exception it raised; the other one is None."""
    err = future.exception()  # waits until the call has finished
    return (None, err) if err is not None else (future.result(), None)


def _draft_checks(repo, cfg, br, clock=SystemClock) -> CompletedProcess:
    """-> the checks of the draft PR BR, waited for up to checks_timeout(cfg), on the head the push reached (head_pushed); raises Blocked naming the still running checks when the wait ends."""
    limit = int(checks_timeout(cfg))
    sha = head_pushed(repo, br, limit, clock)
    try:
        return _pr_checks(repo, cfg, br, limit, sha=sha)
    except CiReadError:
        raise
    except Blocked:
        raise Blocked(f"checks of {br} not finished after {limit}s; still running: {_failing(repo, cfg, br, sha) or 'see the PR'}") from None


def _ci_part(open_and_note: Callable[[], str], repo, cfg, br):
    """-> (open note, checks): opens the draft PR, then waits for its checks. A Blocked of the wait comes back as the value, so the caller can still mark the PR ready first."""
    opened = open_and_note()
    try:
        return opened, _draft_checks(repo, cfg, br)
    except Blocked as err:
        return opened, err


def _red(repo, cfg, br, checks) -> CiRed | None:
    """-> the CiRed of CHECKS when they are red; 'no checks reported' is not red, a Blocked value is not judged here."""
    if isinstance(checks, Blocked) or checks.returncode == 0 or "no checks reported" in (checks.stdout + checks.stderr):
        return None
    sha = checks.args[-1]  # the head sha _pr_checks read
    names = _failing(repo, cfg, br, sha)
    logs = red_log_tails(repo, cfg, sha)
    return CiRed(f"CI red on {br} at {sha}: {', '.join(names) or (checks.stdout + checks.stderr).strip()[-300:]}" + (f"\n{logs}" if logs else ""))


def _ci_note(repo, cfg, br, checks) -> str:
    """-> 'checks green' (with the source when the workflow runs alone were read) or 'no checks configured'; raises the CiRed of red checks."""
    if (red := _red(repo, cfg, br, checks)) is not None:
        raise red
    if checks.returncode:
        return "no checks configured"
    return f"checks green ({CHECK_RUNS_FALLBACK_NOTE})" if CHECK_RUNS_FALLBACK_NOTE in checks.stderr else "checks green"


def _with_findings(a_dir, repo, cfg, stage, br, final, rnd, text) -> str:
    """-> TEXT, plus the findings note when the findings gate reports new alerts (it raises FindingsFound on FAIL)."""
    findings = _findings_gate(a_dir, repo, cfg, stage, br, final, rnd)
    return f"{text}; {findings}" if findings else text


def ready_text(a_dir, repo, cfg, stage, br, final, rnd, *, open_and_note, mark_ready) -> str:
    """-> the pr-ready text. The local gates and the CI part (open, then the check wait) run at once; `mark_ready()` runs only after green gates.
    Raises Blocked for red gates, CiRed for red CI (after the findings gate), and the Blocked of an unopened PR or unfinished checks."""
    if ci_off(cfg):  # no CI: the local gates are the only gates, then the PR is opened and marked ready
        gates = _gates_gate(repo, cfg, br)
        opened = open_and_note()
        return _with_findings(a_dir, repo, cfg, stage, br, final, rnd, f"{gates}; {opened}; {mark_ready()}; {CI_OFF_NOTE}")
    with ThreadPoolExecutor(max_workers=CONCURRENT_STEPS) as pool:
        gates_future = pool.submit(_gates_gate, repo, cfg, br)
        ci_future = pool.submit(_ci_part, open_and_note, repo, cfg, br)
        gates, gate_err = _outcome(gates_future)
        ci, ci_err = _outcome(ci_future)
    if gate_err is not None:  # nothing is marked ready on a red gate
        red = _red(repo, cfg, br, ci[1]) if ci_err is None else None
        if red is None:
            raise gate_err
        _findings_gate(a_dir, repo, cfg, stage, br, final, rnd, str(red))  # new alerts (FAIL) win over both reds
        raise Blocked(f"{red}; {gate_err}")
    if ci_err is not None:  # the PR did not open: nothing to mark ready
        raise ci_err
    opened, checks = ci
    ready = mark_ready()
    if isinstance(checks, Blocked):
        raise checks
    if checks.returncode and "no checks reported" in (checks.stdout + checks.stderr):
        checks = _draft_checks(repo, cfg, br)  # the checks may have started since the first read
    try:
        note = _ci_note(repo, cfg, br, checks)
    except CiRed as red:
        _findings_gate(a_dir, repo, cfg, stage, br, final, rnd, str(red))
        raise red
    return _with_findings(a_dir, repo, cfg, stage, br, final, rnd, f"{gates}; {opened}; {ready}; {note}")
