"""Where a red Test line or task gate began. A red in a file the task changed is the task's to fix and is not compared; for any other the red command runs once
on the stage branch, in a throwaway checkout. The answer stands as lines at the end of the red report (configuration.red_brief.RED_ORIGINS) for people, and
in a record beside it (red_record.py) for the steps that act on it."""

import os
import re
import shlex
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass

from . import gate_hide, gate_slots, red_allowance, red_record, worktree_base, worktree_marks
from .changed_select import BLOCKED_EXIT
from .configuration import DRYRUN_SHELL, FAIL, TEST_TIMEOUT_EXIT, WORK_DIR, project, test_env
from .configuration.red_brief import (
    RED_COMPARE_LIMIT_S,
    RED_ELSEWHERE,
    RED_IN_OWN_FILE,
    RED_LINE_CHARS,
    RED_NAMES_MAX,
    RED_NO_CHECKOUT,
    RED_NOT_COMPARED,
    RED_ON_STAGE,
    RED_ORIGINS,
    RED_RECORD_LINES_MAX,
    RED_SEVERAL_REPOS,
    RED_UNKNOWN,
)
from .plan_dryrun import run_timed
from .plan_testrun import CheckoutError, checkout
from .red_brief import Red, decisive_lines, failing_names, names_file, parse, passed_names

CANNOT_TELL = (TEST_TIMEOUT_EXIT, *BLOCKED_EXIT)  # exits of a command that did not get to its end
NUMBER_RE = re.compile(r"\d+")


@dataclass(frozen=True, slots=True)
class Tools:
    """What the comparison needs from outside: a runner (wt, cmd, env, timeout_s) -> (exit, output), a checkout (stage dir, workspace, ref, repo, seconds
    its setup may take), a clock."""

    run: Callable = run_timed
    tree: Callable = checkout
    clock: Callable[[], float] = time.monotonic


@dataclass(frozen=True, slots=True)
class _Job:
    """The job whose red is compared: workspace D, its stage, the git repo, and the gate slots of the step."""

    d: str
    stage: str
    repo: str
    slots: gate_slots.Slots


def _keys(names, lines) -> dict[str, str]:
    """-> {what two runs of one red are compared by: its text}: the test names, without any the decisive lines with the numbers left out."""
    return {name: name for name in names} or {NUMBER_RE.sub("", line): line for line in lines}


def _hidden(cmd: str, wt: str, d: str) -> str:
    """-> the shell line that runs CMD in WT, a checkout of the project in D, as the gate steps run it: with the sign-in folders hidden (gate_hide)."""
    argv = [*DRYRUN_SHELL, cmd]
    words = gate_hide.words(argv, wt, folder=d)
    return cmd if words == argv else shlex.join(words)


def _outputs(job: _Job, tools: Tools, until: float, ref: str, cmds: list[str]) -> dict[str, tuple[int, str]]:
    """-> {command: (exit, output)} of CMDS in a throwaway checkout of REF, its setup included before UNTIL; a command with no slot or no time left
    gets TEST_TIMEOUT_EXIT."""
    out: dict[str, tuple[int, str]] = {}
    if not cmds:
        return out
    with tools.tree(os.path.join(job.d, WORK_DIR, job.stage), job.d, ref, job.repo, until - tools.clock()) as wt:
        env = test_env({**project(job.d), "repo": "."}, wt)  # the checkout is the repo itself, also where the workspace holds it in a subfolder
        for cmd in cmds:
            wait = gate_slots.WaitBudget(max(0.0, until - tools.clock()))
            with gate_slots.held(job.slots.normal, heavy_n=job.slots.heavy, budget=wait) as got:
                left = until - tools.clock()
                code, output = tools.run(wt, _hidden(cmd, wt, job.d), env, left) if got and left > 0 else (TEST_TIMEOUT_EXIT, "")
            out[cmd] = (code, gate_hide.masked(output))  # like the red report it is compared with
    return out


def _stage_answer(result: tuple[int, str], key: str) -> str:
    """-> the answer for the failure KEY from the run RESULT (exit, output) on the stage branch. In a red run only a test that the run reports as passed is
    green: one it did not get to, or names nowhere, is not known."""
    code, output = result
    if code and key in _keys(failing_names(output), decisive_lines(output)):
        return RED_ON_STAGE
    return RED_ELSEWHERE if not code or key in passed_names(output) else RED_UNKNOWN


def _proof(result: tuple[int, str], keys: set[str]) -> list[str]:
    """-> what the stage branch run RESULT printed for the failures KEYS: the lines that name their files."""
    output = result[1]
    return [key for key in _keys(failing_names(output), ()) if key in keys] + list(decisive_lines(output))


def _own_and_rest(red: Red, changed: list[str]) -> tuple[list[str], dict[str, str]]:
    """-> (the failures of RED in a file of CHANGED, those to compare by key). Without test names the lines tell one failure together: one in a file of the
    task answers for all."""
    keys = _keys(red.names, red.lines)
    own = {key: text for key, text in keys.items() if names_file(text, changed)}
    rest = {key: text for key, text in keys.items() if key not in own}
    return list(own.values()), rest if red.names or not own else {}


def _compared(reds: list[Red], changed: list[str], on_stage: Callable[[list[str]], dict]) -> tuple[dict[str, list[str]], list[str]]:
    """-> ({answer of RED_ORIGINS: the failing tests or lines it holds for}, the proof of the reproduced ones). CHANGED: the files the task changed.
    ON_STAGE(commands) runs them."""
    found: dict[str, list[str]] = {answer: [] for answer in RED_ORIGINS}
    left: list[tuple[Red, dict[str, str]]] = []
    proof: list[str] = []
    for red in reds:
        if red.timed_out:  # it says what ran long, not what is wrong, and would only run long again
            found[RED_UNKNOWN].append(RED_NOT_COMPARED + red.cmd)
            continue
        own, rest = _own_and_rest(red, changed)
        found[RED_IN_OWN_FILE] += own
        if rest:
            left.append((red, rest))
    results = on_stage([red.cmd for red, _ in left])
    for red, rest in left:
        same = set()
        for key, text in rest.items():
            answer = _stage_answer(results[red.cmd], key)
            found[answer].append(text)
            if answer == RED_ON_STAGE:
                same.add(key)
        if same:
            proof += _proof(results[red.cmd], same)
    return found, proof


def origin_of(job_of: tuple[str, str, str], report: str, slots: gate_slots.Slots, tools: Tools | None = None) -> red_record.Origin:
    """-> where each red of the script report text REPORT began; an empty record without a job worktree or a red command. JOB_OF: (workspace, stage, task)."""
    d, stage, task = job_of
    reds, info = parse(report), worktree_base.live_job(d, stage, task)
    if not reds and report.startswith(red_allowance.REFUSAL_HEAD):  # no new red: what the last brief allowed still holds while the dev puts files back
        last = red_allowance.newest(os.path.join(d, WORK_DIR, stage), task)
        return last[1] if last else red_record.Origin()
    if not reds or not info:
        return red_record.Origin()
    _cfg, branch, parts = worktree_marks.task_parts(d, stage, task)
    if len(parts) != 1:
        return red_record.Origin((RED_UNKNOWN + RED_SEVERAL_REPOS,))
    tools, rel, repo = tools or Tools(), parts[0][0], parts[0][1]
    until = tools.clock() + RED_COMPARE_LIMIT_S
    base = worktree_base.base_branch(repo, info["base"])
    changed = worktree_base.git(parts[0][2], "diff", "--name-only", f"{base}...{branch}", check=False).splitlines()
    known = tuple(os.path.join(rel, path) for path in changed)  # from the workspace, as scopeguard names them
    try:
        found, proof = _compared(reds, changed, lambda cmds: _outputs(_Job(d, stage, repo, slots), tools, until, base, cmds))
    except (CheckoutError, RuntimeError, OSError, subprocess.SubprocessError) as e:  # a help for the next dev: without it the red stays what it is
        return red_record.Origin((RED_UNKNOWN + RED_NO_CHECKOUT,), changed=known, error=gate_hide.masked(str(e)))
    lines = [answer + "; ".join(text[:RED_LINE_CHARS] for text in texts[:RED_NAMES_MAX]) for answer, texts in found.items() if texts]
    return red_record.Origin(tuple(lines), tuple(proof[:RED_RECORD_LINES_MAX]), known)


def with_origin(verdict: str, note: str, job_of: tuple[str, str, str], slots: gate_slots.Slots, record: str = "", tools: Tools | None = None) -> str:
    """-> NOTE, the text of a script report with VERDICT, with the answers of origin_of at its end when it is red. They go to the file RECORD too, when one is
    given."""
    if verdict != FAIL:
        return note
    origin = origin_of(job_of, note, slots, tools)
    if record:
        red_record.write(record, origin)
    return "\n".join([note, *origin.lines])
