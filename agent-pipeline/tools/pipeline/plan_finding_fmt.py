"""The shared format of the `mentions` and `done-path` findings: the builders write them, the regexes read them back (cs-plan check --fix)."""

import re

MENTIONS_RE = re.compile(r"^(task-\d+): test (\S+) mentions ")
DONE_PATH_RE = re.compile(r"^done-path: (task-\d+): Done names (\S+) but Predicted paths does not list it$")


def mentions_msg(tid: str, rel: str, sym: str) -> str:
    """-> the `mentions` finding: test file REL of task TID mentions symbol SYM but is not in Predicted paths."""
    return f"{tid}: test {rel} mentions `{sym}` but is not in Predicted paths (add it, or say why it stays)"


def done_path_msg(tid: str, word: str) -> str:
    """-> the `done-path` finding: Done of task TID names WORD, which Predicted paths does not list."""
    return f"done-path: {tid}: Done names {word} but Predicted paths does not list it"


def wave_share_msg(a: str, b: str, rel: str) -> str:
    """-> the `wave-share` finding: task A lists file REL in Predicted paths, task B of the same wave names it in Goal or Done."""
    return f"wave-share: {a} lists {rel} in Predicted paths and {b} names it in Goal or Done, both in one wave (move {b} to a later wave, or list {rel} in its Predicted paths)"
