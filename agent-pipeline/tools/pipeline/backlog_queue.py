"""The queue picker of the backlog loop: one queue of small entries and features, costliest first, then oldest first, a batch cap, a feature that runs alone, and features held behind a blocked feature. Pure: it takes the parsed entries and touches no file; the wake task mounts it. Contract: docs/modules/backlog.md."""

from collections.abc import Sequence

from .backlog_file import Entry
from .configuration import BACKLOG_COST_MIN_USD, BACKLOG_FEATURE_KIND, COST_HOUR_USD


def _is_feature(entry: Entry) -> bool:
    return entry.kind == BACKLOG_FEATURE_KIND


def cost_weight(usd: float, minutes: float) -> float:
    """-> one number in USD to rank costs by: an hour weighs COST_HOUR_USD."""
    return usd + minutes / 60 * COST_HOUR_USD


def _queue_key(entry: Entry) -> tuple[float, str, int]:
    weight = cost_weight(entry.usd, entry.minutes)
    return -weight if weight >= BACKLOG_COST_MIN_USD else 0.0, entry.date, int(entry.id.removeprefix("L"))


def queue_order(entries: Sequence[Entry]) -> list[Entry]:
    """-> every entry, blocked ones included: small entries that cost BACKLOG_COST_MIN_USD or more first, costliest first;
    the rest oldest first, by date, then by the number of the id (L9 before L10)."""
    return sorted(entries, key=_queue_key)


def held_features(entries: Sequence[Entry]) -> list[Entry]:
    """-> the open features that come after a blocked feature in queue order. A blocked feature holds every later feature."""
    held: list[Entry] = []
    blocked_feature_seen = False
    for entry in queue_order(entries):
        if entry.blocked is not None:
            if _is_feature(entry):
                blocked_feature_seen = True
        elif _is_feature(entry) and blocked_feature_seen:
            held.append(entry)
    return held


def next_batch(entries: Sequence[Entry], cap: int) -> list[Entry]:
    """-> the next batch: a ready feature alone, or up to `cap` small entries in queue order, stopped by the next ready feature.

    Blocked entries and held features are skipped, never returned. Empty when nothing is ready. Raises ValueError when `cap` is below 1.
    """
    if cap < 1:
        raise ValueError(f"batch_cap must be at least 1, got {cap}")
    held_ids = {entry.id for entry in held_features(entries)}
    batch: list[Entry] = []
    for entry in queue_order(entries):
        if entry.blocked is not None or entry.id in held_ids:
            continue
        if _is_feature(entry):
            if batch:
                break
            return [entry]
        if len(batch) == cap:
            break
        batch.append(entry)
    return batch
