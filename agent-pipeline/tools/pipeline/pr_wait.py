"""The poll loop of the PR waits: a timed read that logs each attempt and judges pauses, the QUEUED watch, and the reads of the runs, the checks, the head and the mergeability. The PR calls that live in pr_ops are passed in as arguments: no import from pr_ops."""

import sys
import time
from pathlib import Path

from . import pr_base, pr_checkruns
from .configuration import (
    CHECKS_REQUIRED_KEY,
    CI_EMPTY_POLLS,
    CI_POLL_MARGIN_S,
    CI_POLL_S,
    GH_CHECKS_PENDING_RC,
    MASTER_MERGED_STEP,
    QUEUED_NO_START_S,
    final_gates_on_ci,
)
from .pr_base import BlockedError


class SystemClock:
    """The real clock of the merge wait; a test passes a fake with the same two methods, monotonic() and sleep(seconds)."""

    @staticmethod
    def monotonic() -> float:
        return time.monotonic()

    @staticmethod
    def sleep(seconds) -> None:
        time.sleep(seconds)


def _say(line):
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


def poll(read, limit, clock=SystemClock, what="poll"):
    """-> the first value of read() that is not None, reading every CI_POLL_S; None once `limit` seconds have passed. Each read logs one line: attempt, state, elapsed."""
    start = clock.monotonic()
    deadline = start + limit
    attempt = 0
    while True:
        attempt += 1
        got = read()
        now = clock.monotonic()
        _say(f"{what}: attempt {attempt}, state {'pending' if got is None else 'ready'}, elapsed {now - start:.0f}s")
        if got is not None:
            return got
        if now >= deadline:
            return None
        slept_from = clock.monotonic()
        clock.sleep(CI_POLL_S)
        # only the sleep is judged, never the read: a sleep well past CI_POLL_S is a pause (process stopped, usage-limit sleep), not waiting, so its excess moves the deadline
        excess = clock.monotonic() - slept_from - CI_POLL_S
        if excess > CI_POLL_MARGIN_S:
            deadline += excess


def queued_unstarted(runs):
    """-> names of the workflow runs QUEUED with no start time. Only workflow runs carry `started` (_ci_runs); a check run row has none and is not judged here."""
    return [x["name"] for x in runs if x["status"] == "QUEUED" and "started" in x and not x["started"]]


class QueuedWatch:
    """The reads in a row that saw a run QUEUED with no start time. Each such read after the first is one CI_POLL_S sleep, so after QUEUED_NO_START_S of them tick raises Blocked. Counted in reads, not clock time, so a pause does not count."""

    def __init__(self) -> None:
        self.reads = 0

    def tick(self, stuck, br) -> None:
        """One read's verdict. `stuck` holds the names of runs QUEUED with no start time; the count restarts on a read where none is stuck."""
        if not stuck:
            self.reads = 0
            return
        self.reads += 1
        if (self.reads - 1) * CI_POLL_S >= QUEUED_NO_START_S:
            raise BlockedError(
                f"check {stuck[0]} of {br} is QUEUED with no start time after {QUEUED_NO_START_S}s: merge by hand when its checks are green, then skip {MASTER_MERGED_STEP}"
            )


def has_workflows(repo) -> bool:
    """True when REPO has a folder of GitHub workflows."""
    return (Path(repo) / ".github" / "workflows").is_dir()


def workflow_rows(runs) -> list[dict]:
    """-> the workflow runs among RUNS: only they carry `started` (pr_checks.ci_runs), a check run has none."""
    return [x for x in runs if "started" in x]


def _settled(read, polls):
    """-> a read that gives the runs of READ only once they are all finished and the same in more than POLLS reads in a row: a workflow may
    register after another one ended."""
    last, same = None, 0

    def settled():
        nonlocal last, same
        runs = read()
        now = sorted((x["name"], x["status"], x["conclusion"], str(x.get("id"))) for x in runs)
        last, same = now, same + 1 if now == last else 1
        return runs, same > polls and all(x["status"] == "COMPLETED" for x in runs)

    return settled


def _finished(read, polls):
    """-> a read that gives the runs of READ and True once all are finished; no run at all counts after more than POLLS reads."""
    empty = 0

    def finished():
        nonlocal empty
        runs = read()
        empty = empty + 1 if not runs else 0
        return runs, all(x["status"] == "COMPLETED" for x in runs) if runs else empty > polls

    return finished


class RedWatch:
    """The end of a wait on a head that is red already. One failed run decides the head, so only the jobs that ran at the first red read are waited for (their
    failures belong in the same fix round), not the queued ones and not the workflow run, which ends with its last job."""

    def __init__(self) -> None:
        self.running: set[str] | None = None

    def decided(self, runs) -> bool:
        """One read's verdict: True when a run failed and none of the jobs that ran then still runs."""
        now = {x["name"] for x in runs if x["status"] == "IN_PROGRESS" and "started" not in x}
        if not pr_checkruns.failed(runs):
            self.running = None
            return False
        self.running = now if self.running is None else self.running & now
        return not self.running


def ci_wait(head_runs, repo, cfg, br, limit, clock=SystemClock, sha=None):
    """-> the finished runs (workflow and check runs) of the PR head, polled by `poll` (pause rule, attempt log); Blocked after `limit` s, or early when a run sits QUEUED with no start time. An empty list is re-read CI_EMPTY_POLLS times when the repo has workflows (the runs may not exist yet); with the final gates on CI every list is (_settled). A `checks_required` name with no run yet is waited for, and the Blocked names it. A red head ends the wait early (RedWatch). `head_runs(repo, cfg, sha)` reads the runs of the head; `sha` is the head already chosen, None reads the PR head."""
    if sha is None:
        sha = pr_base.view(repo, br, "headRefOid")
    watch, red_watch = QueuedWatch(), RedWatch()
    missing: list[str] = []
    judge = _settled if final_gates_on_ci(cfg) else _finished
    attempt = judge(lambda: head_runs(repo, cfg, sha), CI_EMPTY_POLLS if final_gates_on_ci(cfg) or has_workflows(repo) else 0)

    def read():
        runs, done = attempt()
        missing[:] = pr_checkruns.awaited(runs, cfg.get(CHECKS_REQUIRED_KEY, []))
        if (done and not missing) or red_watch.decided(runs):
            return runs
        watch.tick(queued_unstarted(runs), br)
        return None

    got = poll(read, limit, clock, what=f"checks of {br}")
    if got is None:
        raise BlockedError(f"checks of {br} still running after {limit}s" + (f"; required, never started: {', '.join(missing)}" if missing else ""))
    return got


def checks_read(pr_checks, repo, cfg, br, watch):
    """-> the checks answer (`pr_checks(repo, cfg, br, queued_names=...)`) once no check is pending, else None (a pending check is polled again). `watch` is the QueuedWatch of the wait: a run QUEUED with no start time ticks it."""
    stuck: list[str] = []
    c = pr_checks(repo, cfg, br, queued_names=stuck)
    if c.returncode != GH_CHECKS_PENDING_RC:
        return c
    watch.tick(stuck, br)
    return None


def mergeable_read(repo, br):
    """-> (mergeable,) once GitHub has computed it, else None: UNKNOWN is polled like a pending check."""
    m = pr_base.view(repo, br, "mergeable")
    return None if m == "UNKNOWN" else (m,)


def mergeable_polled(repo, br, limit, clock):
    """-> the mergeability of `br` once GitHub has computed it (polled up to `limit` seconds), None when still unknown."""
    got = poll(lambda: mergeable_read(repo, br), limit, clock, what=f"mergeability of {br}")
    return got[0] if got else None


def head_read(repo, br, before):
    """-> the head sha of `br` once it differs from `before` (the sha before update-branch), else None."""
    sha = pr_base.view(repo, br, "headRefOid")
    return sha if sha != before else None


def _local_tip(repo, br):
    """-> the commit sha of the local branch `br`, None when there is no local branch."""
    r = pr_base.git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{br}")
    return r.stdout.strip() if r.returncode == 0 else None


def _behind(repo, head, tip):
    """True when HEAD is an ancestor of TIP and not TIP: GitHub has not taken the last push yet."""
    return head is not None and head != tip and pr_base.git(repo, "merge-base", "--is-ancestor", head, tip).returncode == 0


def head_pushed(repo, br, limit, clock=SystemClock) -> str | None:
    """-> the head sha of PR branch `br` to read CI on. While the PR head is an ancestor of the local tip of `br`, it is polled by `poll` for `limit` s; Blocked then names both shas. No local branch: the PR head, read once."""
    tip = _local_tip(repo, br)
    if tip is None:
        return pr_base.view(repo, br, "headRefOid")
    seen: list[str | None] = []

    def read():
        head = pr_base.view(repo, br, "headRefOid")
        seen[:] = [head]
        return None if _behind(repo, head, tip) else (head,)

    got = poll(read, limit, clock, what=f"head of {br}")
    if got is None:
        raise BlockedError(f"PR head of {br} is {seen[0]}, behind the pushed tip {tip}: GitHub has not caught up after {limit}s")
    return got[0]
