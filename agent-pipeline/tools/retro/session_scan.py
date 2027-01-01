"""Session-transcript scan for the stage retro: per transcript the turn count, peak prompt context, weighted units, first timestamp, whole-file Reads and grep / local.py / offload tallies.

retro_numbers.py imports these names; this module imports nothing from it (no cycle).
"""

import json
import re

from pipeline.configuration import RETRO_BIG_READ_CHARS, RETRO_GREP_CMD_NAMES, SEARCH_TOOL_NAMES
from pipeline.shellwords import starts_command

from retro import ledger

LP_RE = "(?:" + "|".join(rf"(?:^|[\s;|&(/]){re.escape(n)}" for n in SEARCH_TOOL_NAMES) + ")"  # the tool by any name in SEARCH_TOOL_NAMES


def _count_search(cmd, name, c):
    """Count one tool_use toward the grep / local.py nav / offload tallies in `c`."""
    if name == "Grep":
        c["grep"] += 1
    if name == "Bash" and isinstance(cmd, str):
        if re.search(LP_RE, cmd):
            if re.search(LP_RE + r"\s+(judge|review|bulk|pack|code|log)\b", cmd):
                c["offload"] += 1  # work moved to the local model: no paid tokens
            else:
                c["nav"] += 1
        elif starts_command(cmd, RETRO_GREP_CMD_NAMES):
            c["grep"] += 1


def _result_size(c):
    if isinstance(c, str):
        return len(c)
    return sum(len(x.get("text") or "") for x in c if isinstance(x, dict)) if isinstance(c, list) else 0


def _scan_block(b, uses, big_reads, c):
    """One content block of a transcript record: remember tool_use inputs, tally searches, collect whole-file Reads of big results."""
    if b.get("type") == "tool_use":
        if b.get("id") and b["id"] in uses:
            return  # the same call in a second record of the log (session_totals.tool_uses)
        inp = b.get("input") or {}
        uses[b.get("id")] = (b.get("name"), inp)
        _count_search(inp.get("command") if isinstance(inp, dict) else None, b.get("name"), c)
    elif b.get("type") == "tool_result":
        name, inp = uses.get(b.get("tool_use_id"), (None, {}))
        size = _result_size(b.get("content"))
        if name == "Read" and size > RETRO_BIG_READ_CHARS and not (inp.get("offset") or inp.get("limit")):
            big_reads.append((inp.get("file_path"), size))
        if name:
            uses[b.get("tool_use_id")] = (None, {})  # a second record of the same result counts nothing; the key stays for the check above


def _blocks(o):
    """The dict content blocks of a transcript record."""
    content = (o.get("message") or {}).get("content") if isinstance(o.get("message"), dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _prompt_size(u):
    return sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))


def scan(path):
    """-> dict(turns, peak_ctx, units, first) for one transcript."""
    by_id, first = {}, None
    uses: dict = {}
    big_reads: list = []
    c = {"grep": 0, "nav": 0, "offload": 0}
    with open(path, encoding="utf-8", errors="replace") as f:
        for n, line in enumerate(f):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if not isinstance(o, dict):
                continue
            first = first or o.get("timestamp")
            for b in _blocks(o):
                _scan_block(b, uses, big_reads, c)
            msg = o.get("message") if o.get("type") == "assistant" else None
            if isinstance(msg, dict) and msg.get("usage"):
                by_id[msg.get("id") or f"anon{n}"] = msg
    peak = max((_prompt_size(m["usage"]) for m in by_id.values()), default=0)
    r = ledger.read_log(path, ledger.WEIGHTS)
    return {
        "turns": r["turns"],
        "peak_ctx": peak,
        "units": r["units"],
        "first": ledger.epoch(first) if first else 0.0,
        "big_reads": big_reads,
        "grep": c["grep"],
        "nav": c["nav"],
        "offload": c["offload"],
    }
