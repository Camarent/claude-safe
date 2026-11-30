"""Head predicates of the qrun chain rule, shared by the hook (cmd_guard) and the plan check (plan_testcmd).

After a qrun call only `&&` may follow, and each later part is another qrun call or one simple read-only command.
"""

import os
import re

from .configuration import QRUN_CHAIN_READ_ONLY, QRUN_PATTERN

QRUN_HEAD = re.compile(rf"(?:{QRUN_PATTERN})(?=\s|$)")  # the head of a qrun call: `python3 -I .../qrun.py`, a bare path to it, or cs-qrun
SUBSTITUTION = re.compile(r"\$\(|`|<\(")  # command substitution or process substitution runs a second command
REDIRECT = re.compile(r"[<>]")  # any redirect: a read-only tail may not write or read a file


def is_qrun(head: str) -> bool:
    """-> True when HEAD (the command text from the command word on) opens with a qrun call."""
    return bool(QRUN_HEAD.match(head))


def is_read_only(head: str) -> bool:
    """-> True when the first word of HEAD, by basename (`/bin/ls` counts as `ls`), is in QRUN_CHAIN_READ_ONLY."""
    words = head.split()
    return bool(words) and os.path.basename(words[0]) in QRUN_CHAIN_READ_ONLY


def read_only_tail(head: str, text: str) -> bool:
    """-> True when one `&&` tail is a read-only command (HEAD) and TEXT has no redirect and no substitution."""
    return is_read_only(head) and not REDIRECT.search(text) and not SUBSTITUTION.search(text)
