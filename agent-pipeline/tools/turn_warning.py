#!/usr/bin/env python3
"""turn_warning WARN_AT CAP TEXT: hook after the tool calls of a turn. From turn WARN_AT on, it tells the session to stop looking and to write its report.

A turn is one answer of the model, counted in the session's transcript, as `claude --max-turns` counts it. The pipeline passes this hook to a session with a
turn cap (pipeline/turn_caps.py). Reads the hook JSON on stdin. It never blocks a call: an unreadable transcript or input gives no warning. Stdlib only and no
pipeline import, because it runs after every turn."""

import json
import sys


def turns_of(path: str, calls: list) -> int:
    """-> the model answers in the transcript PATH, without those of its subagents; 0 when it cannot be read. The answer that made the tool CALLS counts
    also when the transcript does not hold it yet."""
    ids: set = set()
    written: set = set()
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                message = rec.get("message") if isinstance(rec, dict) else None
                if isinstance(message, dict) and rec.get("type") == "assistant" and not rec.get("isSidechain"):
                    ids.add(message.get("id"))
                    written.update(b.get("id") for b in message.get("content") or [] if isinstance(b, dict))
    except OSError:
        return 0
    in_flight = any(isinstance(c, dict) and c.get("tool_use_id") not in written for c in calls)
    return len(ids) + in_flight


def warning(turns: int, warn_at: int, cap: int, text: str) -> str:
    """-> the message for a session at TURNS of CAP, "" before WARN_AT."""
    if turns < warn_at:
        return ""
    return f"Turn {turns} of {cap}: your session is cut at turn {cap}. Stop looking and write your report now. {text}"


def main(argv: list[str]) -> int:
    try:
        hook = json.load(sys.stdin)
        found = warning(turns_of(hook["transcript_path"], hook.get("tool_calls") or []), int(argv[0]), int(argv[1]), argv[2])
        event = hook["hook_event_name"]
    except (ValueError, KeyError, TypeError, IndexError):
        return 0
    if found:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": found}}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
