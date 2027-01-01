"""Where a red Test line or task gate began. A red in a file the task changed is the task's to fix and is not compared; for any other the red command runs once
on the stage branch, in a throwaway checkout. The answer stands as lines at the end of the red report (configuration.red_brief.RED_ORIGINS)."""

import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from . import gate_slots, worktree_base, worktree_marks
from .changed_select import BLOCKED_EXIT
from .configuration import FAIL, TEST_TIMEOUT_EXIT, WORK_DIR, project, test_env
from .configuration.red_brief import RED_COMPARE_LIMIT_S, RED_ELSEWHERE, RED_IN_OWN_FILE, RED_LINE_CHARS, RED_NAMES_MAX, RED_ON_STAGE, RED_ORIGINS, RED_UNKNOWN
from .plan_dryrun import run_timed
from .plan_testrun import CheckoutError, checkout
from .red_brief import Red, decisive_lines, failing_names, parse

CANNOT_TELL = (TEST_TIMEOUT_EXIT, *BLOCKED_EXIT)  # exits of a command that did not get to its end
NUMBER_RE = re.compile(r"\d+")


@dataclass(frozen=True, slots=True)
class Tools:
    """What the comparison needs from outside: a runner (wt, cmd, env, timeout_s) -> (exit, output), a checkout (stage dir, workspace, ref, repo), a clock."""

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


def _outputs(job: _Job, tools: Tools, until: float, ref: str, cmds: list[str]) -> dict[str, tuple[int, str]]:
    """-> {command: (exit, output)} of CMDS in a throwaway checkout of REF; a command with no slot or no time left
    before UNTIL gets TEST_TIMEOUT_EXIT."""
    out: dict[str, tuple[int, str]] = {}
    if not cmds:
        return out
    with tools.tree(os.path.join(job.d, WORK_DIR, job.stage), job.d, ref, job.repo) as wt:
        env = test_env({**project(job.d), "repo": "."}, wt)  # the checkout is the repo itself, also where the workspace holds it in a subfolder
        for cmd in cmds:
            wait = gate_slots.WaitBudget(max(0.0, until - tools.clock()))
            with gate_slots.held(job.slots.normal, heavy_n=job.slots.heavy, budget=wait) as got:
                left = until - tools.clock()
                out[cmd] = tools.run(wt, cmd, env, left) if got and left > 0 else (TEST_TIMEOUT_EXIT, "")
    return out


def _names_one(text: str, changed: list[str]) -> bool:
    """-> True when TEXT, a failing test or an output line, names one of the files CHANGED: its path, its file name, or its stem
    before a dot (`test_x.Case`)."""
    stems = (os.path.splitext(os.path.basename(path))[0] for path in changed)
    return any(path in text for path in changed) or any(re.search(rf"(?<![\w/]){re.escape(stem)}\.", text) for stem in stems)


def _stage_answer(red: Red, result: tuple[int, str], key: str) -> str:
    """-> the answer for the failure KEY of RED from the run RESULT (exit, output) on the stage branch. A run that is red and names nothing to compare says
    nothing about it."""
    code, output = result
    names = failing_names(output)
    if code and key in _keys(names, decisive_lines(output)):
        return RED_ON_STAGE
    green = not code or (code not in CANNOT_TELL and bool(red.names and names))
    return RED_ELSEWHERE if green else RED_UNKNOWN


def _answers(reds: list[Red], changed: list[str], on_stage: Callable[[list[str]], dict]) -> dict[str, list[str]]:
    """-> {answer of RED_ORIGINS: the failing tests or lines it holds for}. CHANGED: the files the task changed. ON_STAGE(commands) runs them."""
    found: dict[str, list[str]] = {answer: [] for answer in RED_ORIGINS}
    left: list[tuple[Red, dict[str, str]]] = []
    for red in reds:
        keys = _keys(red.names, red.lines)
        own = {key for key, text in keys.items() if _names_one(text, changed)}
        found[RED_IN_OWN_FILE] += [keys[key] for key in keys if key in own]
        # without test names the lines tell one failure together: one in a file of the task answers for all
        if len(own) < len(keys) and (red.names or not own):
            left.append((red, {key: text for key, text in keys.items() if key not in own}))
    results = on_stage([red.cmd for red, _ in left])
    for red, rest in left:
        for key, text in rest.items():
            found[_stage_answer(red, results[red.cmd], key)].append(text)
    return found


def lines(job_of: tuple[str, str, str], report: str, slots: gate_slots.Slots, tools: Tools | None = None) -> list[str]:
    """-> the lines that say where each red of the script report text REPORT began; [] without a job worktree or a red command. JOB_OF: (workspace, stage,
    task)."""
    d, stage, task = job_of
    reds, info = parse(report), worktree_base.live_job(d, stage, task)
    if not reds or not info:
        return []
    _cfg, branch, parts = worktree_marks.task_parts(d, stage, task)
    if len(parts) != 1:
        return [f"{RED_UNKNOWN}the job holds several repos, and a throwaway checkout holds one"]
    tools, repo = tools or Tools(), parts[0][1]
    until = tools.clock() + RED_COMPARE_LIMIT_S
    base = worktree_base.base_branch(repo, info["base"])
    changed = worktree_base.git(parts[0][2], "diff", "--name-only", f"{base}...{branch}", check=False).splitlines()
    try:
        found = _answers(reds, changed, lambda cmds: _outputs(_Job(d, stage, repo, slots), tools, until, base, cmds))
    except (CheckoutError, RuntimeError, OSError) as e:  # the answer is a help for the next dev: without it the red stays what it is
        return [f"{RED_UNKNOWN}{' '.join(str(e).split())[:RED_LINE_CHARS]}"]
    return [answer + "; ".join(text[:RED_LINE_CHARS] for text in texts[:RED_NAMES_MAX]) for answer, texts in found.items() if texts]


def with_origin(verdict: str, note: str, job_of: tuple[str, str, str], slots: gate_slots.Slots, tools: Tools | None = None) -> str:
    """-> NOTE, the text of a script report with VERDICT, with the lines of `lines` at its end when it is red."""
    return "\n".join([note, *lines(job_of, note, slots, tools)]) if verdict == FAIL else note
