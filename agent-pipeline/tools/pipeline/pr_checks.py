"""CI, check-run and PR-alert gates of a stage PR before its merge: poll the checks, read the alerts, refuse a squash the repo forbids."""

import functools
import json
import os
import subprocess
from typing import Any, NamedTuple

from audit.gate_tail import gate_tail, is_warning

from . import ci_clean, gate_record, pr_base, pr_checkruns, pr_findings, worktree_base
from .ci_drift import ci_commands, ignore_hint
from .configuration import (
    CHECKS_REQUIRED_KEY,
    CHECKS_TIMEOUT_S,
    CI_RUNS_LIMIT,
    GH_CHECKS_PENDING_RC,
    GIT_SAFE_ENV,
    MASTER_MERGED_STEP,
    PR_FAILED_NAMES_DEFAULT,
    PR_FAILED_NAMES_KEY,
    PR_GATE_TAIL_LINES_DEFAULT,
    PR_GATE_TAIL_LINES_KEY,
    QRUN_TMP_BASE,
    SCRATCH_ENV,
    TEST_ENV_KEY,
    all_gates_of,
    ci_gate_env,
    final_gates_of,
    final_gates_on_ci,
    gates_of,
    limit_text,
    merge_gates_of,
    test_env,
    tool_setting,
)
from .configuration.pr_gates import (
    ANSI_CODE,
    CACHED_GREEN_NOTE,
    CHECK_RUNS_FALLBACK_NOTE,
    CONTROL_CHAR,
    COV_GATE_NAME,
    ENV_OUTPUT_RE,
    FAILED_TEST_RE,
    GH_READ_RETRIES,
    GH_TRANSIENT_MARKERS,
    PR_GATES_STEP,
    QUOTE_PREFIX,
)
from .pr_base import BlockedError
from .pr_checkruns import CiReadError
from .pr_findings_brief import write_brief
from .pr_wait import QueuedWatch, SystemClock, checks_read, ci_wait, has_workflows, poll, queued_unstarted, workflow_rows
from .scratch import run_tmpdir


def checks_timeout(cfg) -> float:
    """Seconds a PR step waits for pending checks: pipeline.json `pr_checks_timeout`, else CHECKS_TIMEOUT_S."""
    return float(cfg.get("pr_checks_timeout") or CHECKS_TIMEOUT_S)


def has_origin(repo) -> bool:
    """A repo without `origin` has no PR: never ask gh."""
    return pr_base.git(repo, "remote", "get-url", "origin").returncode == 0


def _run_list_read(repo, sha):
    """-> the `gh run list` result of one commit. A read with empty output or a transient marker (GH_TRANSIENT_MARKERS) is tried again up to GH_READ_RETRIES times; the last result is returned."""
    args = ["gh", "run", "list", "--commit", sha, "--limit", str(CI_RUNS_LIMIT), "--json", "name,status,conclusion,startedAt,databaseId"]
    r = pr_base.run(args, repo)
    for _ in range(GH_READ_RETRIES):
        text = f"{r.stderr or ''} {r.stdout or ''}".lower()
        if r.stdout.strip() and not any(m in text for m in GH_TRANSIENT_MARKERS):
            break
        r = pr_base.run(args, repo)
    return r


def ci_runs(repo, sha) -> list[dict]:
    """-> [{name, status, conclusion, started, id}] (upper case, like a status rollup; started is the startedAt text, "" when none; id is the run databaseId, None when none) of the workflow runs of one commit; [] when the commit has no runs.
    Raises CiReadError when the read fails (no sha, gh error, bad JSON). Reads Actions runs through `gh run list`; the check runs are read by pr_checkruns."""
    if not sha:
        raise CiReadError("the head commit of the PR is unknown: CI cannot be read")
    r = _run_list_read(repo, sha)
    if r.returncode:
        raise CiReadError(f"gh run list failed for {sha}: {(r.stderr or r.stdout).strip()[-200:]}")
    if not r.stdout.strip():
        raise CiReadError(f"gh run list gave no output for {sha}: CI cannot be read (empty output is never no runs)")
    try:
        rows = json.loads(r.stdout)
    except ValueError:
        raise CiReadError(f"gh run list gave no JSON for {sha}") from None
    if not isinstance(rows, list):
        raise CiReadError(f"gh run list gave no run list for {sha}")
    return [
        {
            "name": x.get("name", ""),
            "status": (x.get("status") or "").upper(),
            "conclusion": (x.get("conclusion") or "").upper(),
            "started": x.get("startedAt") or "",
            "id": x.get("databaseId"),
        }
        for x in rows
        if isinstance(x, dict)
    ]


def _head_runs(repo, cfg, sha, fallback=None) -> list[dict]:
    """-> the workflow runs and the check runs of commit SHA as [{name, status, conclusion}] rows; a check run named in `checks_optional` is left out, and so is a pending check run whose workflow run of the same name is COMPLETED with SUCCESS (a stuck check, settled by its run; one in `checks_required` stays, as passed only when its own run succeeded). CiReadError when any read fails.
    When the check runs answer 403 (CheckRunsForbiddenError), the workflow runs alone are the rows, and FALLBACK (a list) gets CHECK_RUNS_FALLBACK_NOTE. Zero rows stay zero rows: no checks reported, never green."""
    optional = cfg.get("checks_optional", [])
    workflow = ci_runs(repo, sha)
    try:
        all_checks = pr_checkruns.check_runs(repo, sha, pr_base.run)
    except pr_checkruns.CheckRunsForbiddenError:
        if fallback is not None:
            fallback.append(CHECK_RUNS_FALLBACK_NOTE)
        return workflow
    settled = pr_checkruns.settled_actions(all_checks, workflow)
    checks = [x for x in all_checks if x["name"] not in optional and x not in settled]
    required = cfg.get(CHECKS_REQUIRED_KEY, [])
    return workflow + checks + [pr_checkruns.settled_required(x, workflow) for x in settled if x["name"] in required]


def _ci_failed(runs, cfg) -> list[str]:
    """-> the names of the red runs (pr_checkruns.red, fail closed) and of the `checks_required` names that did not succeed."""
    return pr_checkruns.not_passed(runs, cfg.get(CHECKS_REQUIRED_KEY, []))


def _left_head(repo, br, sha, runs) -> bool:
    """-> True when the PR head has moved past SHA while a cancelled run of SHA counts: that run is pending, not red, and the next poll reads the new head."""
    return bool(pr_checkruns.cancelled(runs)) and pr_base.view(repo, br, "headRefOid") != sha


NO_CHECKS = "no checks reported"


def no_checks(checks) -> bool:
    """True when CHECKS (pr_checks) say that CI proved nothing: neither green nor red."""
    return bool(checks.returncode) and NO_CHECKS in (checks.stdout + checks.stderr)


def ci_judges(repo, cfg) -> bool:
    """True when CI judges the final gates of REPO: the project says so (`final_gates`), and the repo has an `origin` and no nested
    local repo, whose work CI cannot see (a linked worktree of REPO itself is none)."""
    return final_gates_on_ci(cfg) and has_origin(repo) and not worktree_base.nested_repos(repo)


def left_to_ci(repo, cfg) -> str:
    """-> "final gates left to CI: <names>", so the owner sees what CI must run; "" when CI judges none."""
    names = [g["name"] for g in final_gates_of(cfg)] if ci_judges(repo, cfg) else []
    return f"final gates left to CI: {', '.join(names)}" if names else ""


def _proves_nothing(repo, cfg, runs, jobs_read) -> bool:
    """True when the finished RUNS are no answer: there are none. With the final gates on CI also when a workflow or job was skipped (it may be the
    one that tests; `checks_optional` names a job that may be), when the jobs could not be read (JOBS_READ false), and when no run succeeded, judged by
    the workflow runs alone where the repo has workflows."""
    if not final_gates_on_ci(cfg):
        return not runs
    judges = workflow_rows(runs) if has_workflows(repo) else runs
    return not jobs_read or bool(pr_checkruns.skipped(runs)) or not any(pr_checkruns.is_success(x) for x in judges)


def _refuse_stopped(repo, br, sha, runs) -> None:
    """Raise CiReadError when the finished RUNS of SHA do not judge the code: the PR head has moved on, or the runs were cancelled."""
    head = pr_base.view(repo, br, "headRefOid")
    if head != sha:
        raise CiReadError(f"the head of {br} moved from {sha} to {head} while its checks were read: run the step again")
    if names := pr_checkruns.only_cancelled(runs):
        raise CiReadError(f"checks of {br} at {sha} were cancelled ({', '.join(names)}): run them again, then the step")


def pr_checks(repo, cfg, br, limit=None, queued_names=None, clock=SystemClock, sha=None) -> subprocess.CompletedProcess:
    """Checks of BR -> CompletedProcess: rc 0 green, 1 red or "no checks reported", GH_CHECKS_PENDING_RC pending. Reads the workflow
    runs (`gh run list --commit <head sha>`, inside _ci_runs) and the check runs (pr_checkruns) of the head SHA, never `gh pr checks`; None reads the PR head.
    With the final gates on CI a moved head or cancelled runs raise CiReadError too (_refuse_stopped). A failed read raises CiReadError, never "no checks reported". With `limit`, waits up to `limit` s. With `queued_names` (a list), the names of the runs QUEUED with no start time are appended to it.
    The head sha read is the args of the answer, so a red text can name it."""
    if sha is None:
        sha = pr_base.view(repo, br, "headRefOid")
    fallback: list[str] = []
    runs = ci_wait(functools.partial(_head_runs, fallback=fallback), repo, cfg, br, limit, clock, sha) if limit else _head_runs(repo, cfg, sha, fallback)
    if queued_names is not None:
        queued_names.extend(queued_unstarted(runs))
    pending = bool(pr_checkruns.pending(runs) or pr_checkruns.awaited(runs, cfg.get(CHECKS_REQUIRED_KEY, [])))
    if final_gates_on_ci(cfg) and not pending:
        _refuse_stopped(repo, br, sha, runs)
    else:
        pending = pending or _left_head(repo, br, sha, runs)
    bad = _ci_failed(runs, cfg)
    rc, out = (
        (GH_CHECKS_PENDING_RC, "pending")
        if pending
        else (1, ", ".join(bad))
        if bad
        else (1, NO_CHECKS)
        if _proves_nothing(repo, cfg, runs, not fallback)
        else (0, "")
    )
    source = CHECK_RUNS_FALLBACK_NOTE if fallback else ""
    return subprocess.CompletedProcess(["gh", "run", "list", "--commit", sha or ""], rc, out, source)


def failing(repo, cfg, br, sha=None) -> list[str]:
    """-> the names of the red and the required but not passed runs of the head SHA (_ci_failed); None reads the PR head."""
    if sha is None:
        sha = pr_base.view(repo, br, "headRefOid")
    return _ci_failed(_head_runs(repo, cfg, sha), cfg)


def _quoted(line) -> str:
    """-> LINE as quoted CI output: ANSI codes and control characters removed, then QUOTE_PREFIX in front."""
    return QUOTE_PREFIX + CONTROL_CHAR.sub("", ANSI_CODE.sub("", line))


def _log_tail(out, n) -> str:
    """-> the last N lines of the CI log OUT in log order, each quoted (`_quoted`), coverage warnings dropped; "" when N is 0 or less. Unlike `_tail`, no FAIL line is moved up: the end of the log is the failure's end."""
    if n <= 0:
        return ""
    kept = [line for line in out.rstrip().splitlines() if not is_warning(line)]
    return "\n".join(_quoted(line) for line in kept[-n:])


def _failed_names(out, limit) -> list[str]:
    """-> the first LIMIT distinct failed test names of the log OUT, in log order: a pytest `FAILED path::name` or a unittest `FAIL: name (Class)` line; [] when LIMIT is 0 or less."""
    if limit <= 0:
        return []
    names: list[str] = []
    for pytest_name, unittest_name in FAILED_TEST_RE.findall(ANSI_CODE.sub("", out)):
        name = pytest_name or unittest_name
        if name not in names:
            names.append(name)
    return names[:limit]


def _run_log_tail(repo, run, n, names_limit) -> str:
    """-> the name of the red workflow run RUN, its failed test names (`_failed_names`, at most NAMES_LIMIT) and the last N lines of its `gh run view --log-failed`; a failed read is one note line, never an error."""
    head = f"{run['name']} (run {run['id']})"
    try:
        r = pr_base.run(["gh", "run", "view", str(run["id"]), "--log-failed"], repo)
    except BlockedError as err:
        return f"{head}: failed log unreadable: {err}"
    if r.returncode:
        return f"{head}: failed log unreadable: {(r.stderr or r.stdout).strip()[-200:]}"
    out = r.stdout or ""
    names = _failed_names(out, names_limit)
    named = f"{head}, failed tests: {', '.join(names)}" if names else head
    return f"{named}, last {n} lines:\n{_log_tail(out, n)}"


def red_log_tails(repo, cfg, sha) -> str:
    """-> the failed test names and the log tail of each red workflow run of commit SHA (`_run_log_tail`; N = `pr_gate_tail_lines`, names = `pr_failed_names`), one block per run; "" when N is 0 or less, no workflow run is red, or the run list cannot be read (a check run has no log here)."""
    n = cfg.get(PR_GATE_TAIL_LINES_KEY, PR_GATE_TAIL_LINES_DEFAULT)
    if n <= 0:
        return ""
    names_limit = cfg.get(PR_FAILED_NAMES_KEY, PR_FAILED_NAMES_DEFAULT)
    try:
        rows = ci_runs(repo, sha)
    except (CiReadError, BlockedError):  # the red text stands without the tail
        return ""
    return "\n".join(_run_log_tail(repo, x, n, names_limit) for x in rows if x["id"] is not None and pr_checkruns.red([x]))


def _gate_kw(name, repo) -> dict:
    """-> the runner keywords of one pr-ready gate: the cov gate runs with the CI-like PATH of REPO (ci_gate_path; the rest of the env kept); every other gate gets none, so the host PATH."""
    if name != COV_GATE_NAME:
        return {}
    return {"env": {**os.environ, **GIT_SAFE_ENV, **ci_gate_env(repo)}}


def _run_gate(run_cmd, c, repo, cfg, **kw):
    """-> the result of the shell command C in REPO within the PR_GATE_TIMEOUT_S tool setting of CFG; a time-out raises BlockedError that names the setting."""
    limit = tool_setting("PR_GATE_TIMEOUT_S", cfg=cfg)
    try:
        return run_cmd(["sh", "-c", c], repo, limit, **kw)
    except BlockedError as e:
        if isinstance(e.__cause__, subprocess.TimeoutExpired):
            raise BlockedError(f"{e}: {limit_text('PR_GATE_TIMEOUT_S', limit)}") from e
        raise


def _tail(out, n) -> str:
    """-> the last N lines of OUT that a gate report shows (gate_tail: FAIL lines first, coverage warnings dropped); "" when N is 0 or less."""
    return gate_tail(out, n)


def _red_entry(c, out1, out2, n) -> str:
    """-> the Blocked text of one red gate C: its command, then the last N lines of the first run and of the retry (N 0 = the command only)."""
    if n <= 0:
        return f"`{c}`"
    return f"`{c}`\n  first run, last {n} lines:\n{_tail(out1, n)}\n  retry, last {n} lines:\n{_tail(out2, n)}"


def _gate_tmp_kw(kw, cfg, repo, tmp) -> dict:
    """-> KW with the env TMPDIR = TMP, the gate run's own dir (the host env kept); a project test_env that sets TMPDIR wins and stays as it was."""
    if SCRATCH_ENV in test_env(cfg, repo):
        return kw
    return {**kw, "env": {**(kw.get("env") or os.environ), SCRATCH_ENV: tmp}}


def _red_gate(repo, cfg, g, run_cmd, tail_n) -> str | None:
    """-> the Blocked entry of project gate G when it stays red after its retry; None when it is green. The gate runs with its own TMPDIR, removed whole after it."""
    with run_tmpdir(QRUN_TMP_BASE) as tmp:
        return _red_gate_run(repo, cfg, g, run_cmd, tail_n, _gate_tmp_kw(_gate_kw(g.get("name"), repo), cfg, repo, tmp))


def _red_gate_run(repo, cfg, g, run_cmd, tail_n, kw) -> str | None:
    """-> the verdict of _red_gate for the runner keywords KW: run, then one retry."""
    c = g["cmd"]
    r = _run_gate(run_cmd, c, repo, cfg, **kw)
    if not r.returncode:
        return None
    out1 = (r.stdout or "") + (r.stderr or "")
    again = _run_gate(run_cmd, c, repo, cfg, **kw)
    if not again.returncode:
        return None
    return _red_entry(c, out1, (again.stdout or "") + (again.stderr or ""), tail_n)


def _red_ci_line(c, r) -> str:
    """-> the Blocked entry of the red CI run line C with its run result R: an environment hint when its output names a variable or config error, else the ignore hint."""
    if ENV_OUTPUT_RE.search((r.stdout or "") + (r.stderr or "")):
        return f"`{c}` -> environment, not code: set the variable or add the ignore entry"
    return f'`{c}` -> add `ci_drift_ignore` entry "{ignore_hint(c)}"'


def _passed_gate(repo, c, tree, env=None):
    """The green record of project gate command C on TREE under the test_env setting ENV (skip it), or None: no tree or a record error runs the gate as before. The key is the argv final-test records (`audit/final_check.py`): `sh -c` of C without its qrun prefix."""
    if tree is None:
        return None
    try:
        return gate_record.find_passed(repo, gate_record.shell_argv(c), tree, env=env)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return None


def gates_gate(repo, cfg, br, runner=None, everything=False) -> str:
    """Runs every project gate (`all_gates_of`) and each CI run line no gate covers, in REPO; where CI judges the final gates (ci_judges), `gates_final` and those lines are left to it unless EVERYTHING; a gate with a green record for the identical tree is skipped and named. A red gate runs once more: green on the retry is a flake and counts green; a gate red twice raises Blocked naming it with the last `pr_gate_tail_lines` lines of both runs. `runner(args, cwd, timeout)` -> returncode holder, default `pr_base.run`."""
    run_cmd = runner or pr_base.run
    on_ci = not everything and ci_judges(repo, cfg)
    gates = [*gates_of(cfg), *merge_gates_of(cfg)] if on_ci else all_gates_of(cfg)
    ci = [] if on_ci else ci_commands(repo, cfg)
    left = left_to_ci(repo, cfg) if on_ci else ""
    before = ci_clean.snapshot(repo)
    tail_n = cfg.get(PR_GATE_TAIL_LINES_KEY, PR_GATE_TAIL_LINES_DEFAULT)
    red, skipped = [], []
    try:
        for g in gates:
            # re-hash per gate: an earlier gate may have written files, so the tree is the one this gate would run on.
            hit = _passed_gate(repo, g["cmd"], gate_record.tree_hash(repo), cfg.get(TEST_ENV_KEY) or {})
            if hit is not None:
                skipped.append(CACHED_GREEN_NOTE.format(c=g["cmd"], how=gate_record.skip_note(repo, hit)))
                continue
            entry = _red_gate(repo, cfg, g, run_cmd, tail_n)
            if entry is not None:
                red.append(entry)
        for c in ci:
            r = _run_gate(run_cmd, c, repo, cfg)
            if r.returncode:
                red.append(_red_ci_line(c, r))
    finally:
        ci_clean.remove_new(repo, before)
    if red:
        raise BlockedError(f"{PR_GATES_STEP} red on {br}: {'; '.join(red)}; fix them, then run pr-ready again")
    return "\n".join([f"{PR_GATES_STEP}: {len(gates) + len(ci)} command(s) green", *skipped, *([left] if left else [])])


CI_OFF_NOTE = "CI unavailable by setting: merged on green local gates"


HEAD_BEHIND_TEXT = "head branch is not up to date"  # lowercase: gh's refusal of a squash merge whose PR head lags its base


def ci_off(cfg) -> bool:
    """True when the project set `ci_available` false: no CI runs, so the pipeline waits for none and merges on green local gates."""
    return not cfg.get("ci_available", True)


class CiRedError(BlockedError):
    """A check of the PR is red: _pr_step still reads the PR alerts first, so a new finding is FAIL with a brief, not BLOCKED."""


class FindingsFoundError(BlockedError):
    """New PR alerts before the final round: run maps it to FAIL (the message names the brief), not BLOCKED."""


class FindingsRun(NamedTuple):
    """The run context of the findings gate: the stage dir, repo, config, stage name, PR branch, final-round flag and round number."""

    a_dir: str
    repo: str
    cfg: Any
    stage: str
    br: str
    final: bool
    rnd: int


def findings_gate(run: FindingsRun, ci_red: str = "") -> str:
    """Alerts of the PR -> note. None new: the note lists the old ones. New ones: FindingsFoundError with the brief of round RND, or BlockedError when FINAL. Off without CI or origin. `ci_red` (the CiRedError text, "" when CI is not red) goes into the brief."""
    a_dir, repo, cfg, stage, br, final, rnd = run
    if ci_off(cfg) or not has_origin(repo):
        return ""
    number, base_ref = (pr_base.view(repo, br, f) for f in ("number", "baseRefName"))
    if number is None:
        raise BlockedError(f"cannot read the PR number of {br}: its alerts were not checked")
    # the final gate ignores the keys of earlier rounds: a review comment reported before and still open blocks the merge
    found = pr_findings.pr_alerts(repo, number, base_ref, br)
    new, old = found["new"], found["old"]
    if not new:
        return f"no new findings; old: {', '.join(pr_findings.alert_urls(old, repo)) or 'none'}"
    if final:
        raise BlockedError(pr_findings.blocked_text(new, repo))
    path = write_brief(a_dir, stage, new, rnd, ci_red)
    raise FindingsFoundError(f"{len(new)} new finding(s) on {br}; brief: {path}\n{pr_findings.blocked_text(new, repo)}")


def _squash_forbidden(repo) -> bool:
    """True only when `gh repo view` says squash merges are off; unknown (gh error, odd output) is False."""
    r = pr_base.run(["gh", "repo", "view", "--json", "squashMergeAllowed"], repo)
    try:
        return r.returncode == 0 and json.loads(r.stdout or "{}").get("squashMergeAllowed") is False
    except (ValueError, AttributeError):
        return False


def _checks_wait(repo, cfg, br, clock=SystemClock) -> None:
    """Polls the checks of `br` until none is pending (pr_checks_timeout), then raises Blocked unless they are green. No checks pass, but not with the
    final gates on CI, at the settled read or at the last one: then nothing has judged the head that merges."""
    on_ci = final_gates_on_ci(cfg)
    settled = pr_checks(repo, cfg, br, checks_timeout(cfg), clock=clock) if on_ci else None
    watch = QueuedWatch()
    c = settled if settled and no_checks(settled) else poll(lambda: checks_read(pr_checks, repo, cfg, br, watch), checks_timeout(cfg), clock, f"checks of {br}")
    if c is None:
        waited = f" ({', '.join(failing(repo, cfg, br))})" if cfg.get(CHECKS_REQUIRED_KEY) else ""
        raise BlockedError(f"checks of {br} still pending after the wait{waited}: merge by hand when green, then skip {MASTER_MERGED_STEP}")
    if on_ci and no_checks(c):
        raise BlockedError(f"CI gave no usable result for the head of {br}: check it and merge by hand, then skip {MASTER_MERGED_STEP}")
    if c.returncode and not no_checks(c):
        sha = c.args[-1]
        names = failing(repo, cfg, br, sha)
        raise BlockedError(
            f"checks of {br} at {sha} are not green ({', '.join(names) or 'pending'}): merge by hand when they are, then skip {MASTER_MERGED_STEP}"
        )


def _checks_gate(repo, cfg, br, clock=SystemClock) -> None:
    """Waits for the checks of `br` (_checks_wait) unless `ci_available` is false, then raises Blocked unless squash merges are allowed."""
    if not ci_off(cfg):
        _checks_wait(repo, cfg, br, clock)
    if _squash_forbidden(repo):
        raise BlockedError(f"the repo allows no squash merge (rebase-only or merge-commit-only): merge the PR of {br} by hand, then skip {MASTER_MERGED_STEP}")


def head_recheck(repo, cfg, br, clock) -> str:
    """-> the head sha of `br` that the merge is pinned to. Its checks (_checks_gate: all green) are read after this sha and are the only merge condition on its content: no alert or review comment is read; a head that moves later is refused by GitHub (--match-head-commit). Keeps no state: every merge call re-checks."""
    sha = pr_base.view(repo, br, "headRefOid")
    _checks_gate(repo, cfg, br, clock)
    return sha
