"""The time limit of a command guard. Claude Code lets a tool call through when a PreToolUse hook reaches its timeout (code.claude.com/docs/en/hooks, section
"Timeouts"), so a guard ends itself long before that, with the exit code that denies the call."""

import os
import signal
import sys

from .configuration.wrappers import GUARD_DEADLINE_S

DENY_EXIT = 2  # the one exit code of a hook that blocks the call


def arm(guard: str, seconds: int = GUARD_DEADLINE_S) -> None:
    """End this process with DENY_EXIT when it still runs after SECONDS; the text on stderr names GUARD."""

    def deny(_signum, _frame):
        sys.stderr.write(f"{guard}: no verdict after {seconds} s; the call is denied. Split the command: one plain command per Bash call.\n")
        sys.stderr.flush()
        os._exit(DENY_EXIT)

    signal.signal(signal.SIGALRM, deny)
    signal.alarm(seconds)
