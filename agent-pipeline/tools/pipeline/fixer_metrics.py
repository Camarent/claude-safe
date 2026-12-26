"""Metrics of the auto-fixer: one fixer_run row per fixer session on a paused driver, and the one-line summary the feature retro prints."""

import collections
import os

from pipeline.configuration import EV_DRIVER_RESTART, EV_FIXER_RUN, FIX_STATUSES, METRICS_LOG
from pipeline.util import append_jsonl, now, read_jsonl

RUN_FAILED = "failed"  # a run that wrote no fix report: counts as failed, never as fixed
RUN_STATUSES = (*FIX_STATUSES, RUN_FAILED)


def record_run(stage_dir, *, ask_ids, start, end, status, tokens=None, cost_usd=None, block_digest=None):
    """Append one fixer_run row to stage_dir's metrics log.

    ask_ids: the ask ids the run worked on. start, end: epoch seconds. status: one of RUN_STATUSES.
    tokens and cost_usd are None when the session did not report them. block_digest: the digest of the block text the run
    started on (None when not given). Raises ValueError on an unknown status.
    """
    if status not in RUN_STATUSES:
        raise ValueError(f"unknown fixer run status: {status!r}")
    row = {
        "ev": EV_FIXER_RUN,
        "ts": now(),
        "stage": os.path.basename(os.path.normpath(stage_dir)),
        "ask_ids": list(ask_ids),
        "start": start,
        "end": end,
        "status": status,
        "tokens": tokens,
        "cost_usd": cost_usd,
        "block_digest": block_digest,
    }
    append_jsonl(os.path.join(stage_dir, METRICS_LOG), row)


def read_runs(stage_dir) -> list[dict]:
    """The fixer_run rows of stage_dir's metrics log, oldest first. [] when the log is missing."""
    return [r for r in read_jsonl(os.path.join(stage_dir, METRICS_LOG)) if r.get("ev") == EV_FIXER_RUN]


def record_restart(stage_dir, *, code, t) -> None:
    """Append one driver_restart row to stage_dir's metrics log: the exit CODE of the crashed driver (negative: a signal number), the time T (epoch seconds)."""
    row = {"ev": EV_DRIVER_RESTART, "ts": now(), "stage": os.path.basename(os.path.normpath(stage_dir)), "code": code, "t": t}
    append_jsonl(os.path.join(stage_dir, METRICS_LOG), row)


def read_restarts(stage_dir) -> list[dict]:
    """The driver_restart rows of stage_dir's metrics log, oldest first. [] when the log is missing."""
    return [r for r in read_jsonl(os.path.join(stage_dir, METRICS_LOG)) if r.get("ev") == EV_DRIVER_RESTART]


def summary_line(rows) -> str:
    """-> `fixer runs: N, fixed a, partial b, needs-lead c, failed d, cost $X` over the fixer_run rows of rows.

    Rows of other events are skipped. Cost sums the reported cost_usd values; runs without one are named after the cost.
    """
    runs = [r for r in rows if r.get("ev") == EV_FIXER_RUN]
    counts = collections.Counter(r.get("status") for r in runs)
    cost = sum(r["cost_usd"] for r in runs if r.get("cost_usd") is not None)
    unreported = sum(1 for r in runs if r.get("cost_usd") is None)
    text = f"fixer runs: {len(runs)}, " + ", ".join(f"{s} {counts[s]}" for s in (*FIX_STATUSES, RUN_FAILED)) + f", cost ${cost:.2f}"
    return text + (f" ({unreported} runs without cost)" if unreported else "")
