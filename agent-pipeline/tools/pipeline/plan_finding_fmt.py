"""The shared format of the `mentions` finding: the builder writes it, the regex reads it back (cs-plan check --fix)."""

import re

MENTIONS_RE = re.compile(r"^(task-\d+): test (\S+) mentions ")


def mentions_msg(tid: str, rel: str, sym: str) -> str:
    """-> the `mentions` finding: test file REL of task TID mentions symbol SYM but is not in Predicted paths."""
    return f"{tid}: test {rel} mentions `{sym}` but is not in Predicted paths (add it, or say why it stays)"
