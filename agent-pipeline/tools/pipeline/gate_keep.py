"""Which checks of a gate run need not run: all when one earlier gate run passed them on this very tree, and one that another check of the run contains.

What a kept result has to share with the run it stands for is in `gate_record`; the rules and what they do not cover: docs/modules/gates.md."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from . import gate_record
from .configuration import (
    ENV_GATE_KIND,
    ENV_GATE_RUN,
    GATE_CONTAINED_LINE,
    GATE_KEPT_COUNT_LINE,
    GATE_REUSE_KEY,
    NOT_RUN_CONTAINED,
    NOT_RUN_KEPT,
    PROJECT_DEFAULTS,
    TEST_ENV_KEY,
    all_gates_of,
    gate_parts,
)


@dataclass(frozen=True, slots=True)
class Plan:
    """The commands of one gate run: what to run, and why each other one is not run."""

    run: list[str]  # in the order to run them
    kept: dict[str, dict]  # command -> the record of its pass on this tree
    contained: dict[str, str]  # command -> the name of the check that contains it
    names: dict[str, str]  # command -> check name

    @property
    def not_run(self) -> list[str]:
        """The commands that do not run now, the kept ones first."""
        return [*self.kept, *self.contained]

    def marks(self) -> dict[str, dict]:
        """-> {command: keys of its `gate_cmd` record}: why it did not run, and for a kept result when it passed and the seconds that run took."""
        kept = {c: {"why": NOT_RUN_KEPT, "kept_at": rec["ts"], "kept_seconds": rec.get("secs")} for c, rec in self.kept.items()}
        return kept | {c: {"why": NOT_RUN_CONTAINED, "by": by} for c, by in self.contained.items()}

    def lines(self, repo) -> list[str]:
        """-> the report lines of the checks that do not run now: how many, then for each the run or the check that stands for it. None when all run."""
        if not self.not_run:
            return []
        names = ", ".join(self.names[c] for c in self.not_run)
        return [
            GATE_KEPT_COUNT_LINE.format(n=len(self.not_run), all=len(self.not_run) + len(self.run), names=names),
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
    return Plan(run, {}, contained, {g["cmd"]: g["name"] for g in gates})


def plan(cfg: dict, gates: Sequence[dict], repo: str, path: str | None = None, here: bool = False) -> Plan:
    """-> what of GATES to run in the checkout REPO: all that without_contained leaves, or none of it when one earlier gate run passed them all. PATH: only
    passes with this PATH stand for a run; HERE: only those in this very checkout, not in the worktree of a task. Any doubt about a record means that
    the checks run."""
    todo = without_contained(cfg, gates)
    if not cfg.get(GATE_REUSE_KEY, PROJECT_DEFAULTS[GATE_REUSE_KEY]):
        return todo
    every = _every(cfg, gates)
    parts = gate_parts(list(every.values()))
    terms = {c: gate_record.Terms(path, repo if here else None, tuple(every[n]["cmd"] for n in sorted(parts[todo.names[c]]))) for c in todo.run}
    kept = gate_record.passed_gates(repo, todo.run, cfg.get(TEST_ENV_KEY) or {}, terms)
    return replace(todo, run=[], kept=kept) if kept and len(kept) == len(todo.run) else todo  # a command listed twice always runs


def step_env(kind: str) -> dict[str, str]:
    """-> the environment of one gate run of a driver step: its KIND (GATE_STEP_KINDS) and a new id, which make its passes count for a later gate."""
    return {ENV_GATE_KIND: kind, ENV_GATE_RUN: uuid.uuid4().hex}
