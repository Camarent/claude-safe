"""Split a long notification into numbered parts: nothing is dropped, and a part ends at a blank line, else at a line end, else at a sentence end."""

import re

PART_LINE = "Part {number}/{count}"  # the first line of each part of a split message
PART_LINE_ROOM = len(PART_LINE.format(number=999, count=999)) + 1  # characters kept free in each part for that line and its line break
SENTENCE_GAP_RE = re.compile(r"(?<=[.!?]) ")
WORD_GAP_RE = re.compile(r" ")


def text_units(text: str) -> int:
    """-> the length of TEXT in UTF-16 units, the unit Telegram counts in (a character outside the BMP, such as an emoji, counts 2)."""
    return len(text.encode("utf-16-le")) // 2


def split_message(text: str, limit: int) -> list[str]:
    """-> TEXT as it is when it fits LIMIT UTF-16 units, else its parts in order, each within LIMIT and opened by its PART_LINE."""
    if text_units(text) <= limit:
        return [text]
    parts = _pack(text, limit - PART_LINE_ROOM, _GAPS)
    return [f"{PART_LINE.format(number=n, count=len(parts))}\n{part}" for n, part in enumerate(parts, 1)]


_GAPS = (re.compile(r"\n\n"), re.compile(r"\n"), SENTENCE_GAP_RE, WORD_GAP_RE)  # where a part may end, best first


def _pack(text: str, room: int, gaps: tuple[re.Pattern[str], ...]) -> list[str]:
    """-> TEXT in chunks of at most ROOM units: pieces between matches of the first of GAPS stay together while they fit; a piece that alone is too
    long is split at the next gap. A word longer than ROOM is the one thing cut inside."""
    if text_units(text) <= room:
        return [text]
    if not gaps:
        half = room // 2  # a character has at most 2 units
        return [text[i : i + half] for i in range(0, len(text), half)]
    found = gaps[0].search(text)
    if found is None:
        return _pack(text, room, gaps[1:])
    joint = found[0]
    chunks: list[str] = []
    for piece in gaps[0].split(text):
        if chunks and text_units(chunks[-1] + joint + piece) <= room:
            chunks[-1] += joint + piece
        else:
            chunks.extend(_pack(piece, room, gaps[1:]))
    return [chunk for chunk in chunks if chunk.strip()]
