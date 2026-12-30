"""The turn cap of a session that checks work (auditor, reviewer, examiner, probe): its size, the brief text that names it, and the warning before it ends.
A cap counts turns, never money: the same sum buys different work on each model. It grows with the changed lines the session has to read."""

import json
import re
import shlex
from typing import NamedTuple

from . import gitx, worktree_base, worktree_marks
from .audit_format import stage_range, stage_work_branch
from .audit_phases import audit_dir_of
from .configuration import AUDIT_ESCALATE_SUFFIX, AUDITOR_ESCALATE, AUDITORS, BLOCKED, ESCALATE, REVIEWER, project, tool_cmd
from .configuration.entry_flow import CARD_NOT_CHECKED, EXAMINER_TURNS_KEY, PROBE_TURNS_KEY, UNCHECKED_KEY
from .configuration.turn_limits import (
    REVIEWER_TURNS_KEY,
    TURN_CAP_LINES_KEY,
    TURN_CAP_MAX_KEY,
    TURN_CAP_STEP_KEY,
    TURN_WARN_EVENTS,
    TURN_WARN_SHARE,
)
from .configuration.verdicts import EXAMINER

_LATER_PASS_RE = re.compile(rf"(?:-\d+|{re.escape(AUDIT_ESCALATE_SUFFIX)})$")  # a re-audit or the Opus rerun: neither may escalate


class TurnCap(NamedTuple):
    """The cap of one session: its turns (0 = none), and what its report does with work that is left."""

    turns: int
    left: str

    def prompt(self, text: str) -> str:
        """-> the brief TEXT with the cap named at its end; TEXT unchanged without a cap."""
        if not self.turns:
            return text
        return (
            f"{text}\nTurn cap: your session is cut after {self.turns} turns, and a cut session may leave no report. Do the most important check first. "
            f"A message warns you at turn {_warn_at(self.turns)}: then write the report. {self.left}"
        )

    def args(self, args: list[str]) -> list[str]:
        """-> claude ARGS with the hook that warns the session at TURN_WARN_SHARE of its cap; ARGS unchanged without a cap."""
        if not self.turns:
            return args
        command = f"{tool_cmd('turn_warning.py')} {_warn_at(self.turns)} {self.turns} {shlex.quote(self.left)}"
        hook = [{"hooks": [{"type": "command", "command": command}]}]
        return [args[0], "--settings", json.dumps({"hooks": dict.fromkeys(TURN_WARN_EVENTS, hook)}), *args[1:]]


def _warn_at(turns: int) -> int:
    return max(1, int(turns * TURN_WARN_SHARE))


def _left_text(role: str, step: str) -> str:
    """-> what the report of ROLE in STEP does with what it did not check."""
    if role == REVIEWER:
        how = f"When a criterion is left, answer {ESCALATE} with a line `ESCALATE: not checked: <what>`."
    elif role == EXAMINER:
        how = f'Put each scenario that is left under "{UNCHECKED_KEY}".'
    else:
        word = ESCALATE if role in AUDITOR_ESCALATE and not _LATER_PASS_RE.search(step) else BLOCKED
        how = f"When a part of your remit is left, mark it UNKNOWN and answer {word}."
    return f"List what you did not check: it counts as not checked, never as passed. {how}"


def _base_key(role: str, step: str) -> str:
    """-> the setting with the cap of ROLE in STEP for a small change."""
    if role == REVIEWER:
        return REVIEWER_TURNS_KEY
    if role == EXAMINER:
        return EXAMINER_TURNS_KEY
    return "auditor_escalate_max_turns" if step.endswith(AUDIT_ESCALATE_SUFFIX) else "auditor_max_turns"


def grown(cfg: dict, base: int, lines: int) -> int:
    """-> the cap for LINES changed lines: BASE plus one step per full TURN_CAP_LINES_KEY lines, at most TURN_CAP_MAX_KEY; 0 (no cap) stays 0."""
    if not base:
        return 0
    per = cfg[TURN_CAP_LINES_KEY]
    return min(base + (lines // per * cfg[TURN_CAP_STEP_KEY] if per else 0), cfg[TURN_CAP_MAX_KEY])


def _review_lines(a, task: str) -> int:
    """-> the changed lines of the job branch of TASK in every repo of the job; 0 without a job worktree."""
    try:
        cfg, branch, parts = worktree_marks.task_parts(a.dir, a.stage, task)
        want = stage_work_branch(a, cfg)
        return sum(gitx.changed_lines(tree, f"{worktree_base.base_branch(repo, want)}...{branch}") for _rel, repo, tree in parts)
    except (RuntimeError, OSError):
        return 0


def _audit_lines(a, cfg: dict) -> int:
    """-> the changed lines of the stage's range; 0 when git knows no range."""
    repo = audit_dir_of(a, cfg)
    rng = stage_range(a, cfg, repo)
    return gitx.changed_lines(repo, f"{rng.base}...{rng.head}") if rng.base and rng.head else 0


def cap_of(c, role: str, step: str | None) -> TurnCap:
    """-> the cap of the session of ROLE in STEP of run context C; no cap for a role that checks nothing."""
    if role != REVIEWER and role not in AUDITORS:
        return TurnCap(0, "")
    cfg, step = project(c.dir), step or ""
    lines = _review_lines(c.a, step) if role == REVIEWER else _audit_lines(c.a, cfg)
    return TurnCap(grown(cfg, cfg[_base_key(role, step)], lines), _left_text(role, step))


def probe_cap(cfg: dict) -> TurnCap:
    """-> the cap of a probe: it runs before there is a change, so nothing makes it grow."""
    return TurnCap(grown(cfg, cfg[PROBE_TURNS_KEY], 0), f"Write the card with what you have, and end each line you did not run with {CARD_NOT_CHECKED}.")
