"""The logs of a red CI: the failed test names and the last lines of each red workflow run, and of each red job of a run that still goes on."""

import functools
import subprocess

from audit.gate_tail import is_warning

from . import pr_base, pr_checkruns
from .configuration import PR_FAILED_NAMES_DEFAULT, PR_FAILED_NAMES_KEY, PR_GATE_TAIL_LINES_DEFAULT, PR_GATE_TAIL_LINES_KEY
from .configuration.pr_gates import (
    ANSI_CODE,
    CI_JOB_LOG_API,
    CI_LOG_ERROR_MARK,
    CI_LOG_RAW_FLAG,
    CONTROL_CHAR,
    FAILED_TEST_RE,
    QUOTE_PREFIX,
)
from .pr_base import BlockedError
from .pr_checkruns import CiReadError
from .pr_checks import ci_runs


def _quoted(line) -> str:
    """-> LINE as quoted CI output: ANSI codes and control characters removed, then QUOTE_PREFIX in front."""
    return QUOTE_PREFIX + CONTROL_CHAR.sub("", ANSI_CODE.sub("", line))


def _log_tail(out, n) -> str:
    """-> the last N lines of the CI log OUT in log order, each quoted (`_quoted`), coverage warnings dropped; "" when N is 0 or less. Unlike a gate report,
    no FAIL line is moved up: the end of the log is the failure's end."""
    if n <= 0:
        return ""
    kept = [line for line in out.rstrip().splitlines() if not is_warning(line)]
    return "\n".join(_quoted(line) for line in kept[-n:])


def _failed_names(out, limit) -> list[str]:
    """-> the first LIMIT distinct failed test names of the log OUT, in log order: a pytest `FAILED path::name` or a unittest `FAIL: name (Class)` line;
    [] when LIMIT is 0 or less."""
    if limit <= 0:
        return []
    names: list[str] = []
    for pytest_name, unittest_name in FAILED_TEST_RE.findall(ANSI_CODE.sub("", out)):
        name = pytest_name or unittest_name
        if name not in names:
            names.append(name)
    return names[:limit]


def _run_log(repo, run) -> subprocess.CompletedProcess:
    """-> the log of the failed steps of the finished workflow run RUN."""
    return pr_base.run(["gh", "run", "view", str(run["id"]), "--log-failed"], repo)


def _job_log(repo, job) -> subprocess.CompletedProcess:
    """-> the log of the Actions check run JOB up to its last error line: `gh run view` gives no log while another job of the run is still going, and what
    follows the error is the clean-up of the runner. An older gh has no CI_LOG_RAW_FLAG and needs none."""
    args = ["gh", "api", CI_JOB_LOG_API.format(job=job["job_id"])]
    r = pr_base.run([*args, CI_LOG_RAW_FLAG], repo)
    if r.returncode and CI_LOG_RAW_FLAG in (r.stderr or "") and "unknown flag" in r.stderr:
        r = pr_base.run(args, repo)
    end = (r.stdout or "").rfind(CI_LOG_ERROR_MARK)
    return r if r.returncode or end < 0 else subprocess.CompletedProcess(r.args, 0, r.stdout[:end] + r.stdout[end:].split("\n", 1)[0], r.stderr)


def _log_part(head, read, n, names_limit) -> tuple[list[str], str]:
    """-> (the failed test names, at most NAMES_LIMIT (_failed_names); HEAD, those names and the last N lines) of the log READ() gives; a failed read is one
    note line, never an error."""
    try:
        r = read()
    except BlockedError as err:
        return [], f"{head}: failed log unreadable: {err}"
    if r.returncode:
        return [], f"{head}: failed log unreadable: {(r.stderr or r.stdout).strip()[-200:]}"
    out = r.stdout or ""
    names = _failed_names(out, names_limit)
    named = f"{head}, failed tests: {', '.join(names)}" if names else head
    return names, f"{named}, last {n} lines:\n{_log_tail(out, n)}"


def _jobs_of_open_runs(repo, sha, workflow) -> list[dict]:
    """-> the red Actions jobs of commit SHA whose workflow run is among WORKFLOW and not finished: its own log is not readable yet."""
    still = {x["id"] for x in workflow if x["status"] != "COMPLETED"}
    jobs = pr_checkruns.check_runs(repo, sha, pr_base.run) if still else []
    return [x for x in jobs if x.get("run_id") in still and x.get("job_id") and pr_checkruns.failed([x])]


def red_logs(repo, cfg, sha) -> tuple[list[str], str]:
    """-> (the failed test names, the log tails) of the red workflow runs of commit SHA, and of the red jobs of its runs that still go on: one block per run
    or job (`_log_part`; N = `pr_gate_tail_lines`, names = `pr_failed_names`). ([], "") when N is 0 or less, nothing is red, or the lists cannot be read."""
    n = cfg.get(PR_GATE_TAIL_LINES_KEY, PR_GATE_TAIL_LINES_DEFAULT)
    if n <= 0:
        return [], ""
    limit = cfg.get(PR_FAILED_NAMES_KEY, PR_FAILED_NAMES_DEFAULT)
    try:
        workflow = ci_runs(repo, sha)
        jobs = _jobs_of_open_runs(repo, sha, workflow)
    except (CiReadError, BlockedError):  # the red text stands without the tail
        return [], ""
    red = [x for x in workflow if x["id"] is not None and pr_checkruns.red([x])]
    parts = [_log_part(f"{x['name']} (run {x['id']})", functools.partial(_run_log, repo, x), n, limit) for x in red]
    parts += [_log_part(f"{x['name']} (job {x['job_id']})", functools.partial(_job_log, repo, x), n, limit) for x in jobs]
    return list(dict.fromkeys(name for names, _ in parts for name in names))[: max(limit, 0)], "\n".join(text for _, text in parts)
