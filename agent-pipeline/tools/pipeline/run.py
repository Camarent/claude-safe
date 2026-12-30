"""Run: the typed, frozen state of one pipeline run (project dir, stage, limits, dry-run stubs), built once from the parsed CLI args.
The old `argparse.Namespace` attribute names are kept (dir, stage, feature, dry_run, max_*),
so call sites read the same; --max-waves is folded into max_dispatches."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any

from .configuration import DEV


@dataclass(frozen=True)
class Run:
    dir: str = ""
    stage: str = ""
    feature: str = ""
    dry_run: bool = False
    allow_dirty: bool = False
    max_dispatches: int | None = None
    max_sessions: int | None = None
    max_budget_usd: float | None = None
    tools_baseline: str | None = field(default=None, compare=False)  # fingerprint of the tools this process loaded, taken at its start (cli_wave.main)
    stub: tuple[str, ...] = ()
    session: Any = field(
        default=None, compare=False
    )  # the function that runs one model session (session.py session signature); None: the claude-only session_of. The entry points inject routed_session.session
    host: Any = field(default=None, compare=False)  # overload_wait.Host of this run; None: no timeout is waited out. The entry points inject it
    stub_plan: dict[tuple[str, str], list[str]] = field(default_factory=dict, compare=False)  # --stub parsed once: {(task, role): [verdicts]}
    orch_events: list[dict[str, Any]] = field(default_factory=list, compare=False)  # decide(): the whole log, for counts that history() resets
    in_flight: frozenset = field(default=frozenset(), compare=False)  # ids of dispatches still running: the decision waits for them
    wt_memo: dict[Any, Any] = field(default_factory=dict, compare=False)  # decide(): a per-call cache of git answers (the log is the cache key)

    @classmethod
    def from_args(cls, a: Any) -> Run:
        """Copy the fields an args object (Namespace or any object with .dir/.stage) carries; the others keep their defaults."""
        given = {f.name: getattr(a, f.name) for f in dataclasses.fields(cls) if hasattr(a, f.name) and getattr(a, f.name) is not None}
        given["max_dispatches"] = _dispatch_cap(getattr(a, "max_waves", None), given.get("max_dispatches"))  # --max-waves is an alias of --max-dispatches
        stub = tuple(given.get("stub") or ())
        given["stub"] = stub
        if "stub_plan" not in given:
            given["stub_plan"] = _parse_stub(stub)
        return cls(**given)

    @classmethod
    def of(cls, a: Any) -> Run:
        """A Run stays as it is; anything else is converted."""
        return a if isinstance(a, cls) else cls.from_args(a)

    def at(self, **changes: Any) -> Run:
        """A copy with some fields changed (another stage, a scratch dir)."""
        return dataclasses.replace(self, **changes)


def _dispatch_cap(max_waves: int | None, max_dispatches: int | None) -> int | None:
    """The Sonnet and Opus dispatch cap: --max-dispatches, where --max-waves N is an alias of it. Both given: the smaller applies. 0 or None: not given."""
    given = [v for v in (max_waves, max_dispatches) if v]
    return min(given) if given else None


def _parse_stub(items: tuple[str, ...]) -> dict[tuple[str, str], list[str]]:
    """--stub TASK:ROLE=V1[,V2...] (repeatable) -> {(task, role): [verdicts]}."""
    plan: dict[tuple[str, str], list[str]] = {}
    for item in items:
        who, _, vs = item.partition("=")
        task, _, role = who.partition(":")
        plan[(task, role or DEV)] = [v.strip().upper() for v in vs.split(",") if v.strip()]
    return plan
