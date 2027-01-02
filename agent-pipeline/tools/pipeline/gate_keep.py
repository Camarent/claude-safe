"""Which checks of a gate run need not run: all when one earlier gate run finished green with them on this very tree, and one that another check of the
run contains.

What a kept result has to share with the run it stands for is in `gate_record`; the rules and what they do not cover: docs/modules/gates.md."""

import contextlib
import subprocess
import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace

from . import gate_record
from .configuration import (
    ENV_GATE_KIND,
    ENV_GATE_RUN,
    GATE_ALL_KEPT_LINE,
    GATE_CONTAINED_LINE,
    GATE_KEPT_COUNT_LINE,
    GATE_PARALLEL_KEY,
    GATE_REUSE_KEY,
    NOT_RUN_CONTAINED,
    NOT_RUN_KEPT,
    PROJECT_DEFAULTS,
    TEST_ENV_KEY,
    all_gates_of,
    gate_parts,
)
from .util import strip_qrun_prefix


@dataclass(frozen=True, slots=True)
class Plan:
    """The commands of one gate run: what to run, and why each other one is not run."""

    run: list[str]  # in the order to run them
    kept: dict[str, dict]  # command -> the finished gate run that stands for it, with its own `secs`
    contained: dict[str, str]  # command -> the name of the check that contains it
    names: dict[str, str]  # command -> check name
    groups: dict[str, str]  # command -> its `parallel` group

    @property
    def units(self) -> list[list[str]]:
        """What `run` runs at each step: one command, or those of a group together."""
        return [[self.run[i] for i in unit] for unit in units(self.run, self.groups)]

    @property
    def not_run(self) -> list[str]:
        """The commands that do not run now, the kept ones first."""
        return [*self.kept, *self.contained]

    def marks(self) -> dict[str, dict]:
        """-> {command: keys of its `gate_cmd` record}: why it did not run, and for a kept result when it passed and the seconds that run took."""
        kept = {c: {"why": NOT_RUN_KEPT, "kept_at": rec["ts"], "kept_seconds": rec.get("secs")} for c, rec in self.kept.items()}
        return kept | {c: {"why": NOT_RUN_CONTAINED, "by": by} for c, by in self.contained.items()}

    def kept_line(self) -> str:
        """-> the line that says from which gate run all checks are kept; "" when they run."""
        return GATE_ALL_KEPT_LINE.format(n=len(self.not_run), at=gate_record.passed_at(next(iter(self.kept.values())))) if self.kept else ""

    def only(self, cmds: Collection[str]) -> "Plan":
        """-> this plan for the commands CMDS alone."""
        kept = {c: rec for c, rec in self.kept.items() if c in cmds}
        contained = {c: by for c, by in self.contained.items() if c in cmds}
        return replace(self, run=[c for c in self.run if c in cmds], kept=kept, contained=contained)

    def lines(self, repo) -> list[str]:
        """-> the report lines of the checks that do not run now: how many, then for each the run or the check that stands for it. None when all run."""
        if not self.not_run:
            return []
        names = ", ".join(self.names[c] for c in self.not_run)
        count = GATE_KEPT_COUNT_LINE.format(n=len(self.not_run), all=len(self.not_run) + len(self.run), names=names)
        return [
            self.kept_line() or count,
            *(f"gate {self.names[c]}: skipped, {gate_record.skip_note(repo, rec)}" for c, rec in self.kept.items()),
            *(GATE_CONTAINED_LINE.format(name=self.names[c], by=by) for c, by in self.contained.items()),
        ]


def units(cmds: Sequence[str], groups: Mapping[str, str]) -> list[list[int]]:
    """-> [[index]] in config order; commands of one group run together at the position of the group's first member."""
    found: list[list[int]] = []
    at: dict[str, int] = {}
    for i, c in enumerate(cmds):
        g = groups.get(c)
        if g and g in at:
            found[at[g]].append(i)
            continue
        if g:
            at[g] = len(found)
        found.append([i])
    return found


def _contained(gates: Sequence[dict], parts: Mapping[str, set[str]]) -> dict[str, str]:
    """-> {name: the check of GATES that contains it} for the GATES that another one of them contains; that one is itself in no other."""
    listed = [g["name"] for g in gates]
    inner = {n for name in listed for n in parts[name]}
    return {name: next(by for by in listed if by not in inner and name in parts[by]) for name in listed if name in inner}


def _every(cfg: dict, gates: Sequence[dict]) -> dict[str, dict]:
    """-> {name: entry} of every check of the project, GATES included."""
    return {g["name"]: g for g in (*all_gates_of(cfg), *gates)}


def without_contained(cfg: dict, gates: Sequence[dict]) -> Plan:
    """-> the Plan that runs GATES (entries of the project's checks) but those another one of them contains; it asks for no record. A check that contains
    others runs where the first of them stood, because a check after that place may need what that one writes."""
    inside = _contained(gates, gate_parts(list(_every(cfg, gates).values())))
    entry = {g["name"]: g for g in gates}
    order = dict.fromkeys(inside.get(g["name"], g["name"]) for g in gates)
    run = [entry[name]["cmd"] for name in order]
    contained = {g["cmd"]: inside[g["name"]] for g in gates if g["name"] in inside and g["cmd"] not in run}
    groups = {g["cmd"]: g[GATE_PARALLEL_KEY] for g in gates if g.get(GATE_PARALLEL_KEY)}
    return Plan(run, {}, contained, {g["cmd"]: g["name"] for g in gates}, groups)


def plan(cfg: dict, gates: Sequence[dict], repo: str, path: str | None = None, here: bool = False) -> Plan:
    """-> what of GATES to run in the checkout REPO: all that without_contained leaves, or none of it when one earlier gate run finished green with
    the same commands in the same order (gate_record.passed_run). PATH: only a run with this PATH; HERE: only one in this very checkout. Any doubt about a
    record means that the checks run."""
    todo = without_contained(cfg, gates)
    if not cfg.get(GATE_REUSE_KEY, PROJECT_DEFAULTS[GATE_REUSE_KEY]):
        return todo
    every = _every(cfg, gates)
    parts = gate_parts(list(every.values()))
    inside = tuple(every[n]["cmd"] for n in sorted({n for c in todo.run for n in parts[todo.names[c]]}))
    if len(set(todo.run)) < len(todo.run):  # a command listed twice always runs
        return todo
    done = gate_record.passed_run(repo, todo.units, cfg.get(TEST_ENV_KEY) or {}, gate_record.Terms(path, repo if here else None, inside))
    return replace(todo, run=[], kept={c: {**done, "secs": done["each"].get(strip_qrun_prefix(c))} for c in todo.run}) if done else todo


@dataclass(frozen=True, slots=True)
class GateRun:
    """One gate run of a driver step, from `begin`: run its commands with `env`, then give their results to `finish`."""

    env: dict[str, str]
    started: gate_record.Started

    def finish(self, results: Sequence[tuple]) -> None:
        """Record that the run ended green, so that it can stand for a later one. RESULTS: [(command, exit code, ...)], the last run of each command. Nothing
        for a red, partial or killed run; an error leaves no record, and the checks run again next time."""
        commands = [c for unit in self.started.units for c in unit]
        if sorted(r[0] for r in results) != sorted(commands) or any(r[1] for r in results):
            return
        with contextlib.suppress(OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            gate_record.record_finished(self.started)


def begin(cfg: dict, todo: Plan, repo: str, kind: str, env: Mapping[str, str]) -> GateRun:
    """-> the gate run of the commands that TODO runs in the checkout REPO with the environment ENV: a new id and the KIND (GATE_STEP_KINDS) come into it, and
    the files and the length of the log are noted."""
    step = uuid.uuid4().hex
    tree, at = None, 0
    with contextlib.suppress(OSError, ValueError, TypeError, subprocess.SubprocessError):
        at = gate_record.log_length(repo)
        tree = gate_record.tree_hash(repo) if todo.run else None
    started = gate_record.Started(repo, todo.units, step, kind, tree, at, cfg.get(TEST_ENV_KEY) or {}, env.get("PATH"))
    return GateRun({**env, ENV_GATE_KIND: kind, ENV_GATE_RUN: step}, started)
