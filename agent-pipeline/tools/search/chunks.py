"""How the search index cuts a file into chunks: one per function or class, else fixed windows; and in which order the chunks are embedded."""

from pipeline.configuration import CHUNK_MAX_LINES, CHUNK_SLIVER_LINES, COMMENT_BLOCK_MAX_LINES

CHUNK = 30
ORDER_WINDOW = 256  # chunks sorted by length together
COMMENT = ("//", "#", "/*", "*", "*/", "///", "--")


def _leading_comment_start(lines, ln):
    """First line of the comment block (at most 12 lines) directly above symbol line `ln`, else `ln`."""
    st, up = ln, 0
    while st > 1 and up < COMMENT_BLOCK_MAX_LINES and lines[st - 2].strip().startswith(COMMENT):
        st -= 1
        up += 1
    return st


def _append_piece(out, piece):
    """Add a 40-line-capped piece to `out`; a sliver under 6 lines joins the previous chunk when that stays within 40 lines."""
    if out and piece[1] - piece[0] + 1 < CHUNK_SLIVER_LINES and piece[1] - out[-1][0] + 1 <= CHUNK_MAX_LINES:
        out[-1] = (out[-1][0], piece[1])  # sliver: join the previous chunk
    else:
        out.append(piece)


def spans_for(lines, symlines):
    """Code files: one chunk per function/class (its leading comment included), tiling the file; pieces over 40 lines are split.
    Other files, or code with no symbols: fixed 30-line windows. Chunks under 6 lines join the previous one."""
    n = len(lines)
    if not symlines:
        return [(i + 1, min(i + CHUNK, n)) for i in range(0, n, CHUNK)]
    starts = sorted({_leading_comment_start(lines, ln) for ln in symlines})
    bounds = ([1] if starts[0] > 1 else []) + starts + [n + 1]
    out: list = []
    for a, b in zip(bounds, bounds[1:], strict=False):
        for x in range(a, b, 40):
            _append_piece(out, (x, min(x + 39, b - 1)))
    return out


def build_order(items):
    """Pending items in an order that favours no kind of chunk (by hash), but with chunks of like length side by side, which embeds faster."""
    items = sorted(items, key=lambda it: it[2])
    return [it for k in range(0, len(items), ORDER_WINDOW) for it in sorted(items[k : k + ORDER_WINDOW], key=lambda it: len(it[1]))]
