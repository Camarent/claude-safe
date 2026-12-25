"""The shared format of the `mentions` finding: the builder writes it, the regex reads it back (cs-plan check --fix)."""

import re

MENTIONS_RE = re.compile(r"^(task-\d+): test (\S+) mentions ")


def mentions_msg(tid: str, rel: str, sym: str) -> str:
    """-> the `mentions` finding: test file REL of task TID mentions symbol SYM but is not in Predicted paths."""
    return f"{tid}: test {rel} mentions `{sym}` but is not in Predicted paths (add it, or say why it stays)"


def wave_share_msg(a: str, b: str, rel: str) -> str:
    """-> the `wave-share` finding: task A lists file REL in Predicted paths, task B of the same wave names it in Goal or Done."""
    return f"wave-share: {a} lists {rel} in Predicted paths and {b} names it in Goal or Done, both in one wave (move {b} to a later wave, or list {rel} in its Predicted paths)"
