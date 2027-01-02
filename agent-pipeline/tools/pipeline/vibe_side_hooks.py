"""The hooks of a Mistral Vibe session that judge no call: the approval log, the turn count with its stop, and the warning before the turn cap. The guard of
the calls is vibe_confine.py, whose hook entry starts them. All of them fail open: a bad input never ends a session."""

import contextlib
import json
from collections.abc import Callable

import turn_warning

from .configuration import HOOK_LIMIT_ARG, HOOK_MARK_ARG, HOOK_WARN_ARGS, VIBE_TURN_WARN_TEXT
from .vibe_log import record_blocked, record_turn, stop_reason, turns_taken

NOTIFY, PRE_LLM, POST_TOOL = "notify", "pre-llm", "post-tool"
MODES = (NOTIFY, PRE_LLM, POST_TOOL)


def _warn(argv, state, read_input: Callable[[], dict]) -> None:
    """Add the warning before the turn cap to the output of the call, the one text the model reads before its next turn."""
    warn_at, cap = (int(a) for a in argv[HOOK_WARN_ARGS])
    found = turn_warning.warning(turns_taken(read_input(), state), warn_at, cap, VIBE_TURN_WARN_TEXT)
    if found:
        print(json.dumps({"hook_specific_output": {"additional_context": found}}))


def _count(argv, state, read_input: Callable[[], dict]) -> None:
    """Count the turn, and print the stop deny once LIMIT calls were blocked."""
    with contextlib.suppress(ValueError, OSError):  # a turn that is not counted must not lose the stop below
        record_turn(read_input(), state)
    limit = int(argv[HOOK_LIMIT_ARG]) if len(argv) > HOOK_LIMIT_ARG else 0
    why = stop_reason(state, limit, argv[HOOK_MARK_ARG] if len(argv) > HOOK_MARK_ARG else "blocked")
    if why:
        print(json.dumps({"decision": "deny", "reason": why}))


def run(mode: str, argv: list[str], state: str, read_input: Callable[[], dict]) -> None:
    """Run the hook MODE (one of MODES) with the hook arguments ARGV and the STATE dir of the session. READ_INPUT() -> what Vibe gives the hook."""
    with contextlib.suppress(ValueError, OSError):
        if mode == NOTIFY:
            record_blocked(read_input(), state)
        elif mode == POST_TOOL:
            _warn(argv, state, read_input)
        else:
            _count(argv, state, read_input)
