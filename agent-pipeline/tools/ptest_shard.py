"""ptest shards: split the selected test files into N disjoint groups, so CI runs the coverage tests in parallel jobs.

Each file goes to the group with the smallest total size so far, largest files first: the slowest files land in different shards.
"""

import argparse
import os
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


def shard_share(names: Sequence[str], tests_dir: str, shard: tuple[int, int], label: str) -> list[str] | None:
    """-> the files of SHARD (index, count) among NAMES of TESTS_DIR, weighed by file size; None after printing that shard LABEL has none."""
    share = shard_files(names, {n: os.path.getsize(os.path.join(tests_dir, n)) for n in names}, *shard)
    if not share:
        print(f"ptest: shard {label} has no test files")
        return None
    return share


def add_shard_args(ap: argparse.ArgumentParser) -> None:
    """Add --shard and the exclusive pair --data-keep / --combine to AP."""
    ap.add_argument(
        "--shard",
        metavar="I/N",
        help="run only shard I of N of the selected files (disjoint shards; the slowest files are spread over them); with --cov, pair with --data-keep",
    )
    kept = ap.add_mutually_exclusive_group()
    kept.add_argument(
        "--data-keep", metavar="DIR", help="measure coverage into DIR and keep the data there (no report, no floor): a shard's share for --combine"
    )
    kept.add_argument("--combine", metavar="DIR", help="combine the coverage data kept in DIR, report it against the pyproject fail_under (and --cov-xml)")


def parse_shard_arg(ap, value):
    """-> (index, count) for the --shard value (see parse_shard); a bad value exits through ap.error."""
    try:
        return parse_shard(value)
    except ValueError as err:
        ap.error(str(err))


def check_args(ap, a):
    """-> the parsed args a; --data-keep with --cov-xml exits through ap.error (--combine writes the XML)."""
    if a.data_keep and a.cov_xml:
        ap.error("--data-keep applies no floor and writes no XML: give --cov-xml to --combine")
    return a
