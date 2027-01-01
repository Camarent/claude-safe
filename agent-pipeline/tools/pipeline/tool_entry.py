"""How a tool ends when the settings of the project are wrong: with the error lines and an exit code of its own, never with a traceback."""

import sys
from collections.abc import Callable

from .configuration import BLOCKED, VERDICT_PREFIX
from .configuration.errors import ConfigError

WRONG_SETTINGS_EXIT = 2
REFUSED = "wrong settings: nothing was run"  # the reason under the verdict; the error lines are on stderr


def exit_code(tool: str, main: Callable[[], int | None], verdict: bool = False) -> int | None:
    """-> what MAIN of the tool TOOL returns; WRONG_SETTINGS_EXIT after the lines of a ConfigError on stderr. VERDICT: the driver reads a verdict line
    from this tool, so a BLOCKED one goes to stdout."""
    try:
        return main()
    except ConfigError as e:
        print(f"{tool}: {e}", file=sys.stderr)
        if verdict:
            print(f"{VERDICT_PREFIX}{BLOCKED}\n{REFUSED}")
        return WRONG_SETTINGS_EXIT
