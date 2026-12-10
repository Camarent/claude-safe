"""Shared baseline comparison: a hit key is `rule TAB path TAB symbol`; a baseline line is `key TAB n`, where n is the number of hits with that key. A key with more hits than n is new, and a key with fewer hits than n is gone (its line fails too), so the baseline only shrinks. Every path is an argument; nothing reads the repo."""

from collections import Counter
from collections.abc import Iterable, Mapping

SEP = "\t"
COMMENT = "#"


def hit_line(rule: str, path: str, symbol: str) -> str:
    """-> the baseline key of one hit: `rule`, `path` and `symbol` joined by TAB."""
    return SEP.join((rule, path, symbol))


def read(path: str) -> Counter[str]:
    """-> hit count per key in the baseline file at `path`: each `key TAB n` line gives key -> n. Blank lines and lines starting with '#' are ignored. A missing file is an empty baseline. A line without an integer count raises ValueError."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except FileNotFoundError:
        return Counter()
    counts: Counter[str] = Counter()
    for line in lines:
        s = line.strip()
        if not s or s.startswith(COMMENT):
            continue
        key, _, n = s.rpartition(SEP)
        if not key or not n.isdigit():
            raise ValueError(f"baseline line is not `key TAB n` in {path}: {s}")
        counts[key] = int(n)
    return counts


def write(path: str, hits: Iterable[str], header: str) -> None:
    """Write one `key TAB n` line per distinct key of `hits` (n = its count), sorted by key, preceded by each line of `header` prefixed with '#'."""
    head = [f"{COMMENT} {line}" if line else COMMENT for line in header.splitlines()]
    counts = Counter(hits)
    body = [f"{key}{SEP}{counts[key]}" for key in sorted(counts)]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(head + body) + "\n")


def compare(hits: Iterable[str], baseline: Mapping[str, int]) -> tuple[list[str], list[str]]:
    """-> (new, gone): `new` are keys whose hit count is above their baseline count, `gone` are keys whose baseline count is above their hit count; one entry per key, both sorted."""
    found = Counter(hits)
    new = sorted(key for key, n in found.items() if n > baseline.get(key, 0))
    gone = sorted(key for key, n in baseline.items() if n > found.get(key, 0))
    return new, gone


def report(new: Iterable[str], gone: Iterable[str], label: str) -> list[str]:
    """-> one plain text line per new hit and per gone hit, prefixed with `label`."""
    lines = [f"{label}: {hit} not in baseline" for hit in new]
    lines += [f"{label}: baseline lists a hit that is gone: take the line out: {hit}" for hit in gone]
    return lines
