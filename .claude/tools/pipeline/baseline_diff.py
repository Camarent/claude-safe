"""Shared baseline comparison: a hit key is `rule TAB path TAB symbol`; a hit not in the baseline fails, and a baseline line whose hit is gone fails too, so the baseline only shrinks. Every path is an argument; nothing reads the repo."""

from collections.abc import Iterable

SEP = "\t"
COMMENT = "#"


def hit_line(rule: str, path: str, symbol: str) -> str:
    """-> the baseline key of one hit: `rule`, `path` and `symbol` joined by TAB."""
    return SEP.join((rule, path, symbol))


def read(path: str) -> set[str]:
    """-> set of hit keys in the baseline file at `path`. Blank lines and lines starting with '#' are ignored. A missing file is an empty baseline."""
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except FileNotFoundError:
        return set()
    return {s for s in (line.strip() for line in lines) if s and not s.startswith(COMMENT)}


def write(path: str, hits: Iterable[str], header: str) -> None:
    """Write the sorted, distinct `hits` to `path`, preceded by each line of `header` prefixed with '#'."""
    head = [f"{COMMENT} {line}" if line else COMMENT for line in header.splitlines()]
    body = sorted(set(hits))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(head + body) + "\n")


def compare(hits: Iterable[str], baseline: Iterable[str]) -> tuple[list[str], list[str]]:
    """-> (new, gone): `new` are hit keys not in `baseline`, `gone` are baseline keys no hit matches; both sorted."""
    found = set(hits)
    listed = set(baseline)
    return sorted(found - listed), sorted(listed - found)


def report(new: Iterable[str], gone: Iterable[str], label: str) -> list[str]:
    """-> one plain text line per new hit and per gone hit, prefixed with `label`."""
    lines = [f"{label}: {hit} not in baseline" for hit in new]
    lines += [f"{label}: baseline lists a hit that is gone: take the line out: {hit}" for hit in gone]
    return lines
