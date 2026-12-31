"""The costliest causes of a run: fixer runs, stops, tasks that came back red again and again, slow commands. Counted only from fields the logs already hold."""

import os
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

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


@dataclass(slots=True)
class Cost:
    """What one cause took: how often it happened, the USD of its model sessions, its minutes."""

    count: int = 0
    usd: float = 0.0
    minutes: float = 0.0


def _rows(*parts: str) -> list[dict]:
    return read_jsonl(os.path.join(*parts), quiet=True, dicts_only=True, errors="replace")


def _fixer_runs(metrics: Sequence[dict]) -> Iterator[tuple[str, float, float]]:
    for r in metrics:
        if r.get("ev") == EV_FIXER_RUN:
            yield f"fixer runs on {', '.join(r['ask_ids'])}", r.get("cost_usd") or 0.0, (r["end"] - r["start"]) / 60


def _stops(events: Sequence[dict]) -> Iterator[tuple[str, float, float]]:
    """The time from each stop to the next event, at most RETRO_STOP_MAX_MIN: a longer one is a night, not work of the pipeline."""
    for event, after in zip(events, events[1:], strict=False):
        if event.get("ev") == EV_ASK and "t" in event and "t" in after:
            yield f"stops on {' '.join(ask_task(event).split())[:RETRO_ASK_CAUSE_CHARS]}", 0.0, min((after["t"] - event["t"]) / 60, RETRO_STOP_MAX_MIN)


def _red_tasks(events: Sequence[dict], metrics: Sequence[dict]) -> Iterator[tuple[str, float, float]]:
    """The sessions of a task after its first red result, one item each, when it had RETRO_RED_MIN or more of them."""
    red: dict[str, list[float]] = {}
    for e in events:
        if e.get("ev") == EV_REPORT and e.get("verdict") in RED and "t" in e:
            red.setdefault(e["task"], []).append(e["t"])
    for r in metrics:
        times = red.get(r.get("task") or "", [])
        if r.get("ev") == EV_SESSION and len(times) >= RETRO_RED_MIN and (r.get("ts") or 0.0) > times[0]:
            yield f"sessions of {r['task']} after its first red result", r.get("cost_usd") or 0.0, (r.get("seconds") or 0.0) / 60


def _slow_commands(rows: Sequence[dict]) -> Iterator[tuple[str, float, float]]:
    for r in rows:
        yield f"slow commands in {r['step']}", 0.0, r["seconds"] / 60


def top_costs(stage_dir: str) -> list[tuple[str, Cost]]:
    """-> the RETRO_COST_TOP costliest causes of STAGE_DIR, costliest first; a cause that weighs less than RETRO_COST_MIN_USD is left out."""
    metrics, events = _rows(stage_dir, METRICS_LOG), _rows(stage_dir, ORCH_LOG)
    causes: dict[str, Cost] = {}
    slow = _slow_commands(_rows(stage_dir, RETRO_DIR, SLOW_SUITE_FILE))
    for source in (_fixer_runs(metrics), _stops(events), _red_tasks(events, metrics), slow):
        for cause, usd, minutes in source:
            cost = causes.setdefault(cause, Cost())
            cost.count += 1
            cost.usd += usd
            cost.minutes += minutes
    ranked = sorted(causes.items(), key=lambda item: -cost_weight(item[1].usd, item[1].minutes))
    return [(cause, cost) for cause, cost in ranked if cost_weight(cost.usd, cost.minutes) >= RETRO_COST_MIN_USD][:RETRO_COST_TOP]


def top_cost_signals(stage_dir: str) -> list[tuple[str, str]]:
    """-> the retro signals of the costliest causes of STAGE_DIR."""
    return [(SIGNAL, f"{cause}: {c.count}x, {c.usd:.2f} USD, {c.minutes:.0f} min") for cause, c in top_costs(stage_dir)]
