"""The costliest steps of a run: their fixer runs, stops, sessions after red results and slow commands. Counted only from fields the logs already hold."""

import os
from collections import Counter, defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from itertools import chain

from pipeline.backlog_queue import cost_weight
from pipeline.configuration import (
    BLOCKED,
    ESCALATE,
    EV_FIXER_RUN,
    EV_REPORT,
    EV_SESSION,
    FAIL,
    METRICS_LOG,
    ORCH_LOG,
    RETRO_ASK_CAUSE_CHARS,
    RETRO_COST_MIN_USD,
    RETRO_COST_TOP,
    RETRO_DIR,
    RETRO_RED_MIN,
    RETRO_STOP_MAX_MIN,
    SLOW_SUITE_FILE,
)
from pipeline.event_cause import EV_ASK, ask_task
from pipeline.util import read_jsonl

SIGNAL = "top-cost"  # the name of the signal in a retro numbers file
RED = (FAIL, BLOCKED, ESCALATE)


FIXER_RUN, STOP, REWORK, SLOW = "fixer run", "stop", "session after a red result", "slow command"  # the kinds of cost, as the signal names them
Item = tuple[str, str, float, float]  # step, kind, USD, minutes


@dataclass(slots=True)
class Cost:
    """What one step took beyond a clean run: the USD of its extra model sessions, and the count and minutes per kind."""

    usd: float = 0.0
    counts: Counter[str] = field(default_factory=Counter)
    kinds: dict[str, float] = field(default_factory=lambda: defaultdict(float))

    @property
    def minutes(self) -> float:
        """The fixer runs while its step is stopped, so the longer of the two counts, not the sum."""
        return sum(self.kinds.values()) - min(self.kinds[FIXER_RUN], self.kinds[STOP])


def _rows(*parts: str) -> list[dict]:
    return read_jsonl(os.path.join(*parts), quiet=True, dicts_only=True, errors="replace")


def _fixer_runs(metrics: Sequence[dict]) -> Iterator[Item]:
    """A run on several asks is shared by them."""
    for r in metrics:
        if r.get("ev") == EV_FIXER_RUN:
            asks = r["ask_ids"]
            for ask in asks:
                yield ask, FIXER_RUN, (r.get("cost_usd") or 0.0) / len(asks), (r["end"] - r["start"]) / 60 / len(asks)


def _stops(events: Sequence[dict]) -> Iterator[Item]:
    """The time from each stop to the next event, at most RETRO_STOP_MAX_MIN: a longer one is a night, not work of the pipeline."""
    for event, after in zip(events, events[1:], strict=False):
        if event.get("ev") == EV_ASK and "t" in event and "t" in after:
            step = " ".join(ask_task(event).split())[:RETRO_ASK_CAUSE_CHARS]
            yield step, STOP, 0.0, min((after["t"] - event["t"]) / 60, RETRO_STOP_MAX_MIN)


def _rework(events: Sequence[dict], metrics: Sequence[dict]) -> Iterator[Item]:
    """The sessions of a step after its first red result, one item each, when it had RETRO_RED_MIN or more of them."""
    red: dict[str, list[float]] = {}
    for e in events:
        if e.get("ev") == EV_REPORT and e.get("verdict") in RED and "t" in e:
            red.setdefault(e["task"], []).append(e["t"])
    for r in metrics:
        times = red.get(r.get("task") or "", [])
        if r.get("ev") == EV_SESSION and len(times) >= RETRO_RED_MIN and (r.get("ts") or 0.0) > times[0]:
            yield r["task"], REWORK, r.get("cost_usd") or 0.0, (r.get("seconds") or 0.0) / 60


def _slow_commands(rows: Sequence[dict]) -> Iterator[Item]:
    for r in rows:
        yield r["step"], SLOW, 0.0, r["seconds"] / 60


def top_costs(stage_dir: str) -> list[tuple[str, Cost]]:
    """-> the RETRO_COST_TOP costliest steps of STAGE_DIR, costliest first; one that weighs less than RETRO_COST_MIN_USD is left out.
    All costs of a step are one item, so one cause does not come back as several."""
    metrics, events = _rows(stage_dir, METRICS_LOG), _rows(stage_dir, ORCH_LOG)
    slow = _rows(stage_dir, RETRO_DIR, SLOW_SUITE_FILE)
    steps: dict[str, Cost] = {}
    for step, kind, usd, minutes in chain(_fixer_runs(metrics), _stops(events), _rework(events, metrics), _slow_commands(slow)):
        cost = steps.setdefault(step, Cost())
        cost.usd += usd
        cost.counts[kind] += 1
        cost.kinds[kind] += minutes
    ranked = sorted(steps.items(), key=lambda item: -cost_weight(item[1].usd, item[1].minutes))
    return [(step, cost) for step, cost in ranked if cost_weight(cost.usd, cost.minutes) >= RETRO_COST_MIN_USD][:RETRO_COST_TOP]


def top_cost_signals(stage_dir: str) -> list[tuple[str, str]]:
    """-> the retro signals of the costliest steps of STAGE_DIR."""
    return [
        (SIGNAL, f"{step}: {cost.usd:.2f} USD, {cost.minutes:.0f} min ({', '.join(f'{n}x {kind}' for kind, n in cost.counts.items())})")
        for step, cost in top_costs(stage_dir)
    ]
