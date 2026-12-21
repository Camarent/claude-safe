"""plan.py dryrun: run each task's `Dry run: <cmd>  # expect > N changes` line in a temp worktree of the repo and fail when the tool is a no-op. Opt-in per task; the checkout and `.work` stay untouched."""

import contextlib
import os
import re
import signal
import subprocess
import tempfile

from . import gitx
from .configuration import (
    DRYRUN_COUNT_RE,
    DRYRUN_FIELD,
    DRYRUN_SHELL,
    DRYRUN_TIMEOUT_S,
    GATE_TIMEOUT_S,
    TEST_DRAIN_S,
    TEST_TIMEOUT_EXIT,
)
from .plan_files import read_entries
from .plan_rules import _field, parse_dryrun
from .util import read_text

TIMED_OUT_RE = re.compile(r"timed out after (\S+) s")  # run_timed output of a killed line: the limit it names


def effect_count(output) -> int:
    """The first `<n> changes|updated|records|...` count in OUTPUT, 0 when none."""
    m = re.search(DRYRUN_COUNT_RE, output)
    return int(m[1]) if m else 0


def run_timed(wt, cmd, env=None, timeout_s=GATE_TIMEOUT_S) -> tuple[int, str]:
    """-> (exit code, stdout+stderr) of one shell line CMD run by the shell in WT; ENV (a dict) is added to the environment. A line still going at TIMEOUT_S (default GATE_TIMEOUT_S) is killed with its whole process group and gives TEST_TIMEOUT_EXIT."""
    with subprocess.Popen(
        [*DRYRUN_SHELL, cmd],
        cwd=wt,
        env={**os.environ, **(env or {})},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        start_new_session=True,
    ) as proc:
        try:
            out, err = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):  # the group already ended
                os.killpg(proc.pid, signal.SIGKILL)
            with contextlib.suppress(subprocess.TimeoutExpired):  # an escaped child holds the pipes
                proc.communicate(timeout=TEST_DRAIN_S)
            return TEST_TIMEOUT_EXIT, f"timed out after {timeout_s} s"
    return proc.returncode, out + err


def run_in(wt, cmd, env=None) -> tuple[int, str]:
    """-> (exit code, stdout+stderr) of CMD run by the shell in WT with the dry-run limit; ENV (a dict) is added to the environment of the run."""
    return run_timed(wt, cmd, env, timeout_s=DRYRUN_TIMEOUT_S)


def judge(tid, cmd, want, code, output) -> str:
    """-> problem string or '' for one dry run."""
    if code:
        return f"{tid}: dry run `{cmd}` exited {code}: {output.strip()[-200:]}"
    got = effect_count(output)
    if got <= want:
        return f"{tid}: dry run `{cmd}` reports {got} changes, expected > {want}: the tool is a no-op on the current data"
    return ""


def dryrun_stage(d, repo) -> tuple[int, list[str]]:
    """-> (count of runs, problems) over the tasks of stage D with a `Dry run:` line, run in a throwaway detached worktree of REPO HEAD (removed afterwards)."""
    jobs = []
    for e in read_entries(d):
        spec = parse_dryrun(_field(read_text(os.path.join(d, e["id"] + ".md")), DRYRUN_FIELD))
        if spec:
            jobs.append((e["id"], *spec))
    if not jobs:
        return 0, []
    probs = []
    with tempfile.TemporaryDirectory(prefix="plan-dryrun-") as tmp:
        wt = os.path.join(tmp, "wt")
        added = gitx.run(repo, "worktree", "add", "--detach", wt, "HEAD")
        if added.returncode:
            return 0, [f"dryrun: git worktree add failed: {added.stderr.strip()}"]
        try:
            for tid, cmd, want in jobs:
                code, out = run_in(wt, cmd)
                if msg := judge(tid, cmd, want, code, out):
                    probs.append(msg)
        finally:
            gitx.run(repo, "worktree", "remove", "--force", wt)
            gitx.run(repo, "worktree", "prune")
    return len(jobs), probs
