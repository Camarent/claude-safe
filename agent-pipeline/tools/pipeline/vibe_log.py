"""vibe_log: the state files of a Mistral Vibe job session: the pre_tool call log, the refused-call log and the stop rule over them.

- record_call, record_blocked, log_blocked: append one JSON line per call, approval notice or refusal to the state dir.
- refused_before, refused_calls, stop_reason: read those lines back (a repeat refusal, the refusal list, the run stop).
This module imports no rules module: the rules module that runs the hook imports it and re-exports these names.
"""

import json
import os
import re

from .configuration import VIBE_LOG_TEXT_MAX, VIBE_SAME_REFUSAL_STOP

CALLS_LOG = "vibe-calls.jsonl"  # the pre_tool calls of one session, one JSON line each (the state dir of the session)
BLOCKED_LOG = "vibe-blocked.jsonl"  # the calls that waited for an approval, one JSON line each
TURNS_LOG = "vibe-turns.jsonl"  # the model calls (turns) of a session and its subagents, one JSON line each
HOOK_LOGS = (CALLS_LOG, BLOCKED_LOG, TURNS_LOG)
RULE_PART_RE = re.compile(
    r"`[^`]*`|(?<![\w.])/\S*"
)  # a backticked span or an absolute path: the parts of a refusal that change between two refusals of one rule
RULE_PLACEHOLDER = "<path>"  # what rule_of puts in place of each RULE_PART_RE match
REFUSED = "refused"  # the "kind" of a BLOCKED_LOG row the guard refused: only these count toward the same-rule stop
APPROVAL = "approval"  # the "kind" of a BLOCKED_LOG row written from an approval_requested notice: it counts toward the total cap only


def target_of(tool_input) -> str:
    """-> what a call with TOOL_INPUT acts on: its command, else its path. The name of the path key differs between the tools (`path`, `file_path`,
    `filePath`), so any key that ends with "path" counts; "" when the input holds none."""
    if not isinstance(tool_input, dict):
        return ""
    paths = (value for key, value in tool_input.items() if str(key).lower().endswith("path") and isinstance(value, str) and value)
    return str(tool_input.get("command") or next(paths, ""))


def append_line(path, record) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def read_rows(path) -> list[dict]:
    """-> the JSON lines of the log at PATH (none when it does not exist; a line that is no JSON object is skipped)."""
    rows = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except OSError:
        return []
    return rows


def record_call(data, state) -> None:
    """Log the pre_tool call: the approval notice that follows names only the tool, so the command is read from here."""
    append_line(os.path.join(state, CALLS_LOG), {"tool": data.get("tool_name"), "command": target_of(data.get("tool_input"))[:VIBE_LOG_TEXT_MAX]})


def record_turn(data, state) -> None:
    """Count a model call (the pre_llm payload DATA) for its session: a re-run in the same home and a subagent have their own session id."""
    append_line(os.path.join(state, TURNS_LOG), {"session": data.get("session_id")})


def turns_taken(data, state) -> int:
    """-> the model calls logged for the session of the hook payload DATA; 0 inside a subagent, whose turns are not those the cap counts."""
    if data.get("parent_session_id"):
        return 0
    return sum(row.get("session") == data.get("session_id") for row in read_rows(os.path.join(state, TURNS_LOG)))


def record_blocked(data, state) -> None:
    """An `approval_requested` notice: a headless run cannot answer it, so the call is refused. Log it with the command of the last pre_tool call."""
    if data.get("notification_type") != "approval_requested":
        return
    calls = read_rows(os.path.join(state, CALLS_LOG))
    last = calls[-1] if calls else {}
    append_line(
        os.path.join(state, BLOCKED_LOG),
        {
            "kind": APPROVAL,
            "tool": data.get("tool_name") or last.get("tool"),
            "command": last.get("command", ""),
            "why": str(data.get("message") or data.get("reason") or "needs an approval")[:VIBE_LOG_TEXT_MAX],
        },
    )


def log_blocked(state, tool, why) -> None:
    """Count a call the guard refused: the model sees the reason, and too many refusals stop the run (stop_reason)."""
    try:
        calls = read_rows(os.path.join(state, CALLS_LOG))
        last = calls[-1] if calls else {}
        append_line(
            os.path.join(state, BLOCKED_LOG),
            {"kind": REFUSED, "tool": last.get("tool") or tool, "command": last.get("command", ""), "why": str(why)[:VIBE_LOG_TEXT_MAX]},
        )
    except OSError:
        pass


def refused_before(state, why) -> bool:
    """True when the state dir STATE's log already holds a refusal with the same WHY (compared as logged, up to VIBE_LOG_TEXT_MAX)."""
    text = str(why)[:VIBE_LOG_TEXT_MAX]
    return any(row.get("why") == text for row in read_rows(os.path.join(state, BLOCKED_LOG)))


def refused_calls(state) -> list[dict]:
    """-> every refused call logged in the state dir STATE as {tool, command, why}, in full (the log keeps each text up to VIBE_LOG_TEXT_MAX); [] when none."""
    return [
        {"tool": str(row.get("tool") or ""), "command": str(row.get("command") or ""), "why": str(row.get("why") or "")}
        for row in read_rows(os.path.join(state, BLOCKED_LOG))
    ]


def rule_of(why) -> str:
    """-> the rule of the refusal WHY: its text with each backticked span and each absolute path replaced by RULE_PLACEHOLDER. Two refusals of one rule (the same form with another target) give the same rule."""
    return RULE_PART_RE.sub(RULE_PLACEHOLDER, str(why))


def _same_rule_rows(blocked) -> list[dict]:
    """-> the logged refusals of the first rule that VIBE_SAME_REFUSAL_STOP refusals reached; [] when none did (0 = no same-rule stop). Approval notices are not refusals and never count."""
    if not VIBE_SAME_REFUSAL_STOP:
        return []
    refusals = [b for b in blocked if b.get("kind") == REFUSED]
    rules = [rule_of(b.get("why") or "") for b in refusals]
    for rule in rules:
        if rules.count(rule) >= VIBE_SAME_REFUSAL_STOP:
            return [b for b, r in zip(refusals, rules, strict=True) if r == rule]
    return []


def _seen(rows) -> str:
    """-> the calls of ROWS with their refusal, one '; ' list."""
    return "; ".join(f"{b.get('command') or b.get('tool')} [{b.get('why') or 'refused'}]" for b in rows)


def stop_reason(state, limit, mark) -> str:
    """-> the answer that ends the run: when LIMIT or more calls waited for an approval (LIMIT 0: never), or when VIBE_SAME_REFUSAL_STOP refusals of one rule came; else ''. It starts with MARK."""
    blocked = read_rows(os.path.join(state, BLOCKED_LOG))
    if not limit:
        return ""
    if len(blocked) >= limit:
        return (
            f"{mark}: {len(blocked)} tool calls were refused and not run (the guard denied them, or they needed an approval that a headless run cannot give): "
            f"{_seen(blocked[:limit])}. Stopped instead of trying more forms of the same call."
        )
    same = _same_rule_rows(blocked)
    if same:
        return (
            f"{mark}: {len(same)} tool calls were refused by the same rule and not run: {_seen(same)}. Stopped instead of trying more forms of the same call."
        )
    return ""
