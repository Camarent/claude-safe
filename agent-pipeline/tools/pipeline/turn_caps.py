"""The turn cap of a session that checks work (auditor, reviewer, examiner): its size, the text that names it, and the warning before it ends.
A cap counts turns, never money: the same sum buys different work on each model. It grows with the changed lines the session has to read."""

import json
import shlex
import sys
from typing import NamedTuple

from . import session_totals, worktree_base, worktree_marks
from .audit_format import stage_range, stage_work_branch
from .audit_phases import audit_dir_of
from .configuration import AUDIT_ESCALATE_SUFFIX, AUDITOR_ESCALATE, AUDITORS, REVIEWER, SYSTEM_FLAG, project, tool_cmd
from .configuration.entry_flow import EXAMINER_TURNS_KEY, UNCHECKED_KEY
from .configuration.exam_batches import EXAM_LOOK_TURNS
from .configuration.turn_limits import (
    AUDITOR_RERUN_TURNS_KEY,
    AUDITOR_TURNS_KEY,
    REVIEWER_TURNS_KEY,
    TURN_CAP_LINES_KEY,
    TURN_CAP_MAX_KEY,
    TURN_CAP_STEP_KEY,
    TURN_WARN_EVENT,
    TURN_WARN_SHARE,
)
from .configuration.verdicts import EXAMINER
from .review_size import changed_lines
from .unfinished import left_verdict


def warn_turn(cap: int) -> int:
    """-> the turn of a session with the turn CAP after whose tool calls the first warning comes."""
    return max(1, int(cap * TURN_WARN_SHARE))


def reached_limit(used: dict) -> bool:
    """-> True when the session with the usage USED was cut at its turn cap or got the warning before it. Its answers are counted in its transcript as the hook
    counts them; the `turns` that claude reports count tool results and run far ahead of the cap. A session with a cap whose answers cannot be counted (hung,
    stopped, killed at its wall cap) counts as one that got there. Without a cap (a Vibe run, a setting of 0) there is no such limit."""
    cap = used.get("turn_cap") or 0
    if not cap or used.get("cap_hit"):
        return bool(cap)
    answers = session_totals.answers_of(used.get("sid"))
    return not answers or answers > warn_turn(cap)  # the last answer calls no tool, so the warning reaches only a session that goes on


class TurnCap(NamedTuple):
    """The cap of one session: its turns (0 = none), and what its report does with work that is left."""

    turns: int
    left: str

    def args(self, args: list[str]) -> list[str]:
        """-> claude ARGS with the text that names the cap and the hook that warns at TURN_WARN_SHARE of it; ARGS unchanged without a cap. Both are claude
        options and not a part of the prompt: another provider gets the prompt alone and has the limits of its own route. Only where ARGS hold a system text
        already (a reviewer, which runs on claude only) the text opens the prompt: claude takes one such option, and the cap differs between tasks, which would
        end the sharing of that text."""
        if not self.turns:
            return args
        warn_at = warn_turn(self.turns)
        text = (
            f"Turn cap: your session is cut after {self.turns} turns, and a cut session may leave no report. Do the most important check first. "
            f"A message warns you at turn {warn_at}: then write the report. {self.left}"
        )
        command = f"{tool_cmd('turn_warning.py')} {warn_at} {self.turns} {shlex.quote(self.left)}"
        hooks = {TURN_WARN_EVENT: [{"hooks": [{"type": "command", "command": command}]}]}
        settings = ["--settings", json.dumps({"hooks": hooks})]
        if SYSTEM_FLAG in args:
            return [args[0], *settings, *args[1:-1], f"{text}\n\n{args[-1]}"]
        return [args[0], SYSTEM_FLAG, text, *settings, *args[1:]]


def _left_text(role: str, step: str) -> str:
    """-> what the report of ROLE in STEP does with what it did not check."""
    if role == EXAMINER:
        return (
            f'What you did not check counts as not checked, never as passed: put each scenario that is left under "{UNCHECKED_KEY}". '
            "Give no report on an entry you did not start."
        )
    return (
        f'Only what this cap stops you from checking goes in the list "{UNCHECKED_KEY}" of your status block, one entry per part, and then you '
        f"answer {left_verdict(role, step)}: it counts as not checked, never as passed. A normal limit of your method, such as a sample, stands in the "
        "report text and not in the list."
    )


def _under(cfg: dict, turns: int, room: int = 0) -> int:
    """-> TURNS, at most TURN_CAP_MAX_KEY less ROOM; a maximum of 0 is none."""
    top = cfg[TURN_CAP_MAX_KEY]
    return min(turns, max(1, top - room)) if top else turns


def grown(cfg: dict, base: int, lines: int, room: int = 0) -> int:
    """-> the cap for LINES changed lines: BASE plus one step per full TURN_CAP_LINES_KEY lines, at most the maximum less ROOM; 0 (no cap) stays 0."""
    if not base:
        return 0
    per = cfg[TURN_CAP_LINES_KEY]
    return _under(cfg, base + (lines // per * cfg[TURN_CAP_STEP_KEY] if per else 0), room)


def _audit_turns(cfg: dict, lines: int, rerun: bool) -> int:
    """-> the cap of an audit that has an Opus RERUN: the first pass stays one step below the maximum, the rerun is at least one step above the first pass."""
    step = max(1, cfg[TURN_CAP_STEP_KEY])
    first = grown(cfg, cfg[AUDITOR_TURNS_KEY], lines, step)
    if not rerun:
        return first
    turns = grown(cfg, cfg[AUDITOR_RERUN_TURNS_KEY], lines)
    return _under(cfg, max(turns, first + step)) if turns and first else turns


def _told(cfg: dict, key: str, turns: int) -> int:
    """-> TURNS, the cap that came from the setting KEY; one stderr line when it is below what the setting asks for."""
    if turns < cfg[key]:
        print(f"wave: `{key}` {cfg[key]} is cut to {turns} turns by `{TURN_CAP_MAX_KEY}` {cfg[TURN_CAP_MAX_KEY]}", file=sys.stderr, flush=True)
    return turns


def _review_lines(a, task: str) -> int:
    """-> the changed lines of the job branch of TASK in every repo of the job; 0 without a job worktree."""
    try:
        cfg, branch, parts = worktree_marks.task_parts(a.dir, a.stage, task)
        want = stage_work_branch(a, cfg)
        return sum(changed_lines(a.dir, tree, f"{worktree_base.base_branch(repo, want)}...{branch}") for _rel, repo, tree in parts)
    except (RuntimeError, OSError):
        return 0


def _audit_lines(a, cfg: dict) -> int:
    """-> the changed lines of the stage's range; 0 when git knows no range."""
    repo = audit_dir_of(a, cfg)
    rng = stage_range(a, cfg, repo)
    return changed_lines(a.dir, repo, f"{rng.base}...{rng.head}") if rng.base and rng.head else 0


def cap_of(c, role: str, step: str | None, looks: int = 1) -> TurnCap:
    """-> the cap of the session of ROLE in STEP of run context C; no cap for a role that checks nothing. LOOKS: the entries an examiner session holds; the
    cap grows with each after the first, also past the maximum, which is for one piece of work."""
    if role != REVIEWER and role not in AUDITORS:
        return TurnCap(0, "")
    cfg, step = project(c.dir), step or ""
    lines = _review_lines(c.a, step) if role == REVIEWER else _audit_lines(c.a, cfg)
    rerun = step.endswith(AUDIT_ESCALATE_SUFFIX)
    key = {REVIEWER: REVIEWER_TURNS_KEY, EXAMINER: EXAMINER_TURNS_KEY}.get(role, AUDITOR_RERUN_TURNS_KEY if rerun else AUDITOR_TURNS_KEY)
    turns = _audit_turns(cfg, lines, rerun) if role in AUDITOR_ESCALATE else grown(cfg, cfg[key], lines)
    return TurnCap(_told(cfg, key, turns) + (EXAM_LOOK_TURNS * (looks - 1) if turns and looks > 1 else 0), _left_text(role, step))
