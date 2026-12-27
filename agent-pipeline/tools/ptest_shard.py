"""ptest shards: split the selected test files into N disjoint groups, so CI runs the coverage tests in parallel jobs.

Each file goes to the group with the smallest total size so far, largest files first: the slowest files land in different shards.
"""

from collections.abc import Mapping, Sequence


def parse_shard(value: str) -> tuple[int, int]:
    """-> (index, count) of a shard given as I/N, 1 <= I <= N. Raises ValueError otherwise."""
    left, sep, right = value.partition("/")
    try:
        index, count = int(left), int(right)
    except ValueError as err:
        raise ValueError(f"shard must be I/N, got {value!r}") from err
    if not sep or not 1 <= index <= count:
        raise ValueError(f"shard must be I/N with 1 <= I <= N, got {value!r}")
    return index, count


def shard_files(names: Sequence[str], sizes: Mapping[str, int], index: int, count: int) -> list[str]:
    """-> the names of shard INDEX (1-based) of COUNT. NAMES keep their order; ties go to the lowest shard, so the split is the same every run."""
    totals = [0] * count
    shards: list[list[str]] = [[] for _ in range(count)]
    for name in names:
        target = min(range(count), key=lambda k: (totals[k], k))
        shards[target].append(name)
        totals[target] += sizes[name]
    return shards[index - 1]
