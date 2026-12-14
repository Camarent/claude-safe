"""plan.py testrun: run each task's `Test:` line once in a throwaway worktree of the repo HEAD before dispatch, and reject a line that cannot validate its task (no test matches, bad command). A failing test is accepted: the change it checks is the missing work. Tasks of Type webtest or report are skipped; the checkout and `.work` stay untouched."""

import fnmatch
import glob
import os
import shlex
import sys
import tempfile
import time

from . import gitx, task_text
from .configuration import PLAN_TESTRUN_TMP_PREFIX, TESTRUN_MISSING_RUNNER_EXIT, TESTRUN_SYNC_SETTING
from .configuration.project import project
from .plan_dryrun import run_in
from .plan_files import paths_in, read_entries, task_type
from .util import read_text

TEST_FIELD = "Test"
SKIP_TYPES = ("webtest", "report")  # no dev worktree to test: the web-tester or the report reader checks them
NO_MATCH_EXIT = 3  # the runner's "skipped or empty" exit: nothing ran
BAD_COMMAND_EXITS = (126,)  # shell: found but not executable (a missing runner, exit TESTRUN_MISSING_RUNNER_EXIT, is a setup note)
BAD_COMMAND_MARKERS = ("command not found", "No such file")


def sync_cmd_of(repo) -> str | None:
    """-> the project's `testrun_sync_cmd` setting of REPO: the command run once when a Test line's runner is missing, None = no sync."""
    return project(repo).get(TESTRUN_SYNC_SETTING)


def creates_tests(cmd, predicted, wt) -> bool:
    """True when every test-file token of CMD (a `.py` word, quotes and globs allowed) is listed in PREDICTED and matches no file in the HEAD worktree WT: the task creates the test it names."""
    toks = [t for t in shlex.split(cmd) if t.endswith(".py")]
    if not toks or wt is None:
        return False
    for tok in toks:
        if not any(fnmatch.fnmatch(p, tok) or fnmatch.fnmatch(p, "*/" + tok) for p in predicted):
            return False
        if glob.glob(os.path.join(wt, tok)):
            return False
    return True


def judge(tid, cmd, code, output, predicted=(), wt=None) -> str:
    """-> problem string or '' for one Test line run once in a fresh worktree. PREDICTED are the task's Predicted paths, WT the HEAD worktree: a no-match exit on a test file the task creates is accepted. A missing runner (TESTRUN_MISSING_RUNNER_EXIT) is no problem here: testrun_stage reports it as a setup note."""
    if code == TESTRUN_MISSING_RUNNER_EXIT:
        return ""
    if code == NO_MATCH_EXIT or "no test files match" in output:
        if creates_tests(cmd, predicted, wt):
            return ""
        return f"{tid}: Test `{cmd}` matched no test (exit {code}): fix the path or the test name"
    first = cmd.split()[0] if cmd.split() else ""
    if code in BAD_COMMAND_EXITS or "command not found" in output or ("No such file" in output and first and first in output):
        return f"{tid}: Test `{cmd}` cannot run (exit {code}): {output.strip()[-200:]}"
    return ""


def testrun_stage(d, repo, runner=run_in, sync_cmd=None) -> tuple[int, list[str]]:
    """-> (count of Test lines run, problems) over the tasks of stage D; each line runs once by RUNNER(wt, cmd) in a throwaway detached worktree of REPO HEAD (removed afterwards). A line that exits TESTRUN_MISSING_RUNNER_EXIT gets one `setup:` note on stderr, not a problem: when SYNC_CMD is set it runs once in the worktree first and the line runs again."""
    jobs = []
    predicted = {}
    for e in read_entries(d):
        text = read_text(os.path.join(d, e["id"] + ".md"))
        if task_type(text) not in SKIP_TYPES:
            jobs += [(e["id"], cmd) for cmd in task_text.field(text, TEST_FIELD) if cmd]
            predicted[e["id"]] = paths_in(text)
    if not jobs:
        return 0, []
    probs = []
    with tempfile.TemporaryDirectory(prefix=PLAN_TESTRUN_TMP_PREFIX) as tmp:
        wt = os.path.join(tmp, "wt")
        added = gitx.run(repo, "worktree", "add", "--detach", wt, "HEAD")
        if added.returncode:
            return 0, [f"testrun: git worktree add failed: {added.stderr.strip()}"]
        try:
            t0 = time.monotonic()
            synced = False
            for i, (tid, cmd) in enumerate(jobs, 1):
                code, out = runner(wt, cmd)
                if code == TESTRUN_MISSING_RUNNER_EXIT and sync_cmd and not synced:
                    synced = True  # once per stage: the sync puts the runner in the worktree for the lines after it too
                    runner(wt, sync_cmd)
                    code, out = runner(wt, cmd)
                if code == TESTRUN_MISSING_RUNNER_EXIT:
                    print(f"setup: {tid} Test `{cmd}` exit {code}: its runner is missing in a fresh checkout (not a plan error)", file=sys.stderr, flush=True)
                elif msg := judge(tid, cmd, code, out, predicted[tid], wt):
                    probs.append(msg)
                print(f"testrun: {i}/{len(jobs)} {tid} {time.monotonic() - t0:.1f} s", file=sys.stderr, flush=True)
        finally:
            gitx.run(repo, "worktree", "remove", "--force", wt)
            gitx.run(repo, "worktree", "prune")
    return len(jobs), probs
