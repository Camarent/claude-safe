"""Whole-session totals from the persisted transcript (CLAUDE_PROJECTS_DIR/*/<id>.jsonl).

The claude result json covers only the last segment of a segmented session; the transcript covers all of it.
"""

import contextlib
import glob
import json
import os
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import turn_warning

from . import prices
from .configuration.paths import CLAUDE_PROJECTS_DIR

USAGE_KEYS = {  # result key -> assistant message usage key
    "input": "input_tokens",
    "output": "output_tokens",
    "cache_read": "cache_read_input_tokens",
    "cache_write": "cache_creation_input_tokens",
}


def transcript_paths(session_id) -> list[str]:
    """-> the transcript files of SESSION_ID; [] for an empty or non-id value."""
    if not session_id or not str(session_id).replace("-", "").isalnum():
        return []
    return glob.glob(os.path.join(os.path.expanduser(CLAUDE_PROJECTS_DIR), "*", f"{session_id}.jsonl"))


def answers_of(session_id) -> int:
    """-> the model answers of SESSION_ID in its transcripts, counted as the turn_warning hook counts them (the turn cap counts these,
    never the tool results that claude reports as `turns`); 0 when no transcript holds the session."""
    return max((turn_warning.turns_of(path, []) for path in transcript_paths(session_id)), default=0)


def _stamp(text) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def _assistant_usage(rec: dict) -> tuple[str, dict[str, int]] | None:
    """-> (message id, numeric token counts by usage key) of an assistant record; None for any other or malformed record."""
    msg = rec.get("message")
    if rec.get("type") != "assistant" or not isinstance(msg, dict) or not isinstance(msg.get("id"), str) or not msg["id"]:
        return None
    usage = msg.get("usage") or {}
    if not isinstance(usage, dict):
        return None
    counts = {key: usage.get(key) or 0 for key in USAGE_KEYS.values()}
    if not all(isinstance(n, int) for n in counts.values()):
        return None
    return msg["id"], counts


def _records(path) -> Iterator[dict]:
    """The JSON object lines of one transcript; a line that is no JSON object is skipped and a bad UTF-8 byte is replaced. An OSError goes to the caller."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):
                yield rec


def tool_uses(path) -> Iterator[tuple[str, dict]]:
    """(tool name, input) of each tool call of one transcript, in order; malformed records and blocks are skipped, an unreadable file gives none.
    Claude Code may log one call in two records (the assistant message and its copy in a request record): a block id counts once."""
    seen: set[str] = set()
    try:
        for rec in _records(path):
            msg = rec.get("message")
            content = msg.get("content") if isinstance(msg, dict) else None
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_use" and isinstance(block.get("name"), str) and block["name"]:
                    call = block.get("id")
                    if isinstance(call, str):
                        if call in seen:
                            continue
                        seen.add(call)
                    inp = block.get("input")
                    yield block["name"], inp if isinstance(inp, dict) else {}
    except OSError:
        return


def _result_text(block) -> str:
    """-> the text of a tool_result BLOCK, whose content is a text or a list of parts."""
    content = block.get("content")
    if isinstance(content, str):
        return content
    return "".join(str(part.get("text") or "") for part in content or [] if isinstance(part, dict))


def tool_results(path) -> Iterator[tuple[str, dict, str, bool]]:
    """(tool name, input, text of the answer, whether it failed) of each answered tool call of one transcript, in order; an unreadable file gives none."""
    calls: dict[str, tuple[str, dict]] = {}
    seen = set[str]()
    try:
        for rec in _records(path):
            msg = rec.get("message")
            content = msg.get("content") if isinstance(msg, dict) else None
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use" and str(block.get("id")) not in seen:  # a transcript may hold the same exchange twice
                    seen.add(str(block.get("id")))
                    inp = block.get("input")
                    calls[str(block.get("id"))] = (str(block.get("name")), inp if isinstance(inp, dict) else {})
                elif block.get("type") == "tool_result" and (call := calls.pop(str(block.get("tool_use_id")), None)):
                    yield *call, _result_text(block), bool(block.get("is_error"))
    except OSError:
        return


def answers_in(path) -> Iterator[tuple[str, int, list[tuple[str, dict]]]]:
    """(message id, context tokens after it, [(tool name, input)]) of each assistant record of one transcript, in order, without those of subagents. One answer
    may have several records, each with its own calls. An unreadable file gives none."""
    try:
        for rec in _records(path):
            found = None if rec.get("isSidechain") else _assistant_usage(rec)
            if found:
                content = rec["message"].get("content")
                blocks = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_use"] if isinstance(content, list) else []
                yield found[0], sum(found[1].values()), [(str(b.get("name")), b["input"]) for b in blocks if isinstance(b.get("input"), dict)]
    except OSError:
        return


def _read_records(path, last_usage: dict, stamps: list) -> None:
    """Add the last usage of each assistant message id (into LAST_USAGE) and each record timestamp
    (into STAMPS) of one transcript; bad lines and records are skipped."""
    for rec in _records(path):
        stamp = _stamp(rec.get("timestamp"))
        if stamp:
            stamps.append(stamp)
        found = _assistant_usage(rec)
        if found:
            last_usage[found[0]] = found[1]


def cost_of(session_id) -> float:
    """-> USD of the whole session by the price table, for a session that ended before claude could say it; 0.0 when no transcript or no price is found."""
    costs: dict[str, float] = {}
    for path in transcript_paths(session_id):
        with contextlib.suppress(OSError):
            for rec in _records(path):
                if found := _assistant_usage(rec):
                    used = (found[1][key] for key in USAGE_KEYS.values())
                    costs[found[0]] = prices.cost(rec["message"].get("model"), *used) or 0.0
    return round(sum(costs.values()), 6)


def totals_of(session_id) -> dict[str, Any]:
    """-> {turns, input, output, cache_read, cache_write, seconds} of the whole session: distinct
    assistant message ids, summed tokens, first to last timestamp (seconds only when the transcript
    holds a timestamp); {} when no readable transcript holds an assistant message."""
    last_usage: dict[str, dict] = {}
    stamps: list[datetime] = []
    for path in transcript_paths(session_id):
        try:
            _read_records(path, last_usage, stamps)
        except OSError:
            continue
    if not last_usage:
        return {}
    out: dict[str, Any] = {"turns": len(last_usage)}
    for key, usage_key in USAGE_KEYS.items():
        out[key] = sum(u[usage_key] for u in last_usage.values())
    if stamps:  # no timestamps: leave seconds to the caller's result value
        out["seconds"] = round((max(stamps) - min(stamps)).total_seconds(), 1)
    return out
