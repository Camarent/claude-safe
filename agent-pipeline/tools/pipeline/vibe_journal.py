"""vibe_journal: the final answer and the tool calls of a Vibe run, from the JSON journal it prints (`--output json`)."""

import json

from .configuration import VIBE_BLOCKED_MARK, VIBE_STOP_NOTICE
from .vibe_confine import PATH_KEYS

ERROR_MAX = 300  # chars of an error text of vibe that are kept


def _dict(value):
    """-> VALUE when it is a dict, else {}."""
    return value if isinstance(value, dict) else {}


def _message_text(entry):
    """-> the text of one assistant message entry (all its text parts joined)."""
    return "".join(c.get("text", "") for c in entry.get("content") or [] if isinstance(c, dict))


def _call_row(entry):
    """-> the {tool, command, status, why} row of one effect entry; status is denied when the call was skipped or refused;
    why is the denial text (the error message, '' when none)."""
    detail, state = _dict(entry.get("detail")), _dict(entry.get("state"))
    error = _dict(state.get("error"))
    denied = state.get("status") == "skipped" or error.get("code") == "tool_denied"
    tool_input = _dict(detail.get("input"))
    # a shell call keeps its command; a write call keeps its path (the first PATH_KEYS value that is set)
    target = tool_input.get("command") or next((tool_input[k] for k in PATH_KEYS if tool_input.get(k)), "")
    return {
        "tool": str(detail.get("toolName", "?")),
        "command": str(target),
        "status": "denied" if denied else str(state.get("status", "")),
        "why": str(error.get("message") or "")[:ERROR_MAX],
    }


def read_journal(text):
    """-> (final assistant text, tool call rows) of the stdout of `vibe --output json`: a JSON list of journal entries. Each effect entry is one tool call;
    ("", []) when the text is not that list."""
    try:
        entries = json.loads(text)
    except ValueError:
        return "", []
    if not isinstance(entries, list):
        return "", []
    final, calls = "", []
    for e in (x for x in entries if isinstance(x, dict)):
        if e.get("role") == "assistant" and e.get("type") == "message":
            final = _message_text(e) or final
        elif e.get("type") == "effect":
            calls.append(_call_row(e))
        elif e.get("type") == "notice" and str(e.get("message", "")).startswith(VIBE_STOP_NOTICE):
            final = str(e["message"])[len(VIBE_STOP_NOTICE) :]  # a stop hook ended the run: its reason is the answer, whatever the model said before
    return final, calls


def with_journal(export, journal):
    """-> EXPORT with the result text and the tool calls of the stdout journal filled in where the export lacks them (the real export has neither)."""
    if export is None:
        return None
    final, calls = read_journal(journal)
    out = dict(export)
    if final and (not out.get("result") or final.startswith(VIBE_BLOCKED_MARK)):  # a stop hook's answer wins over any earlier text
        out["result"] = final
    if not out.get("tool_calls") and calls:
        out["tool_calls"] = calls
    return out
