"""The rows of a list in a brief, up to a cap, and the files that hold the rest."""

from collections.abc import Sequence

from .configuration.entry_flow import FACTS_MAX_CHARS, FACTS_MAX_ROWS


def capped(rows: Sequence[tuple[str, str]]) -> str:
    """-> the lines of ROWS, each (line, the file that holds it), one under the other: at most FACTS_MAX_ROWS and FACTS_MAX_CHARS of them, then one line that
    names the files of the rest. A first line that is too long alone is cut."""
    shown: list[str] = []
    for line, _ in rows[:FACTS_MAX_ROWS]:
        if sum(map(len, shown)) + len(line) > FACTS_MAX_CHARS:
            break
        shown.append(line)
    if rows and not shown:
        return f"{rows[0][0][:FACTS_MAX_CHARS]} ...\n{_rest(rows)}"
    left = rows[len(shown) :]
    return "\n".join([*shown, *([_rest(left)] if left else [])])


def _rest(rows: Sequence[tuple[str, str]]) -> str:
    files = list(dict.fromkeys(file for _, file in rows))
    more = f" and {len(files) - FACTS_MAX_ROWS} more files beside them" if len(files) > FACTS_MAX_ROWS else ""
    return f"- {len(rows)} more in full: read {', '.join(files[:FACTS_MAX_ROWS])}{more}"
