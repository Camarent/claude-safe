"""Wave and tool-use numbers for the stage retro: per-wave cost, tools-missing and the session-log readers behind them. Moved out of retro_numbers unchanged; callers import the names from this module."""

import os
import statistics

from pipeline.util import read_jsonl

WAVE_MULT, WAVE_MIN = 2.0, 3  # wave-cost: a wave above this x the median wave cost, needs this many waves
WAVE_FLOOR_USD = 0.25  # wave-cost: cheaper waves are never flagged (with `depends` a "wave" is one scheduler tick worth cents, so the ratio alone is noise)
NOTOOLS_SHARE = 0.5  # tools-missing: more than this share of sessions without tool data


def json_lines(path):
    """Every line of a JSONL file that parses as a JSON object, in order (other JSON values and garbage are skipped)."""
    return read_jsonl(path, quiet=True, dicts_only=True, errors="replace")


def _session_records(path):
    """The `session` records of metrics.jsonl."""
    return [r for r in json_lines(path) if r.get("ev") == "session"]


def _wave_tools(ss):
    """-> (tools {name: [calls, est. cost]}, roles {agent: {name: calls}}, sessions without tool data, wave cost) for one wave's sessions."""
    tools: dict = {}
    roles: dict = {}
    notools, cost = 0, 0.0
    for r in ss:
        c = float(r.get("cost_usd") or 0)
        cost += c
        t = {k: int(v) for k, v in (r.get("tools") or {}).items() if isinstance(v, (int, float)) and v > 0}
        n = sum(t.values())
        if not n:
            notools += r.get("agent") != "script"  # a script step runs no model: no tool data by design
            continue
        rl = roles.setdefault(r.get("agent") or "?", {})
        for k, v in t.items():
            a = tools.setdefault(k, [0, 0.0])
            a[0] += v
            a[1] += c * v / n
            rl[k] = rl.get(k, 0) + v
    return tools, roles, notools, cost


def wave_breakdown(metrics_path):
    """Per-wave lines from metrics.jsonl `session` records: sessions, cost, tool calls with share and ESTIMATED cost
    (session cost split by that session's tool-call share), per-role calls. Sessions without tools count as "no tool data"."""
    if not metrics_path or not os.path.exists(metrics_path):
        return []
    waves: dict = {}
    for r in _session_records(metrics_path):
        waves.setdefault(r.get("wave"), []).append(r)
    out = []
    for w, ss in sorted(waves.items(), key=lambda kv: str(kv[0])):
        tools, roles, notools, cost = _wave_tools(ss)
        out.append(f"-- wave {w}: {len(ss)} session(s), ${cost:.2f}, {notools} with no tool data")
        total = sum(a[0] for a in tools.values())
        if total:
            out.append("   tool            calls  share  est. cost (estimated, not measured per tool)")
            for k, (n, c) in sorted(tools.items(), key=lambda kv: -kv[1][0])[:12]:
                out.append(f"   {k[:14]:<14} {n:>6} {n / total:>5.0%}  ${c:.2f}")
            for a, rl in sorted(roles.items()):
                out.append(f"   role {a}: " + ", ".join(f"{k} {v}" for k, v in sorted(rl.items(), key=lambda kv: -kv[1])[:8]))
    return out


def _no_tool_data(r):
    """True for a model session whose record has no positive tool-call count."""
    t = r.get("tools")
    return r.get("agent") != "script" and not (isinstance(t, dict) and any(isinstance(v, (int, float)) and v > 0 for v in t.values()))


def _wave_costs(sessions):
    """{wave: summed cost_usd} over model sessions that name a wave; script steps would drag the median to $0."""
    waves: dict = {}
    for r in sessions:
        if r.get("agent") != "script" and r.get("wave") is not None:
            waves[r.get("wave")] = waves.get(r.get("wave"), 0.0) + float(r.get("cost_usd") or 0)
    return waves


def _wave_kinds(sessions):
    """{wave: kind} where a wave's kind is the sorted tuple of the agents of its model sessions (script steps excluded)."""
    agents: dict = {}
    for r in sessions:
        if r.get("agent") != "script" and r.get("wave") is not None:
            agents.setdefault(r.get("wave"), set()).add(r.get("agent") or "?")
    return {w: tuple(sorted(a)) for w, a in agents.items()}


def _wave_cost_signals(waves, kinds):
    """wave-cost signals for waves costing more than WAVE_MULT x the median wave of their own kind (and at least WAVE_FLOOR_USD).
    A kind with fewer than WAVE_MIN waves gives no signal; `kinds` maps each wave to its kind (see `_wave_kinds`)."""
    by_kind: dict = {}
    for w, c in waves.items():
        by_kind.setdefault(kinds.get(w, ()), {})[w] = c
    flagged = []
    for kind, group in by_kind.items():
        if len(group) < WAVE_MIN:
            continue
        med = statistics.median(group.values())
        flagged += [(c, w, med, kind) for w, c in group.items() if med and c > WAVE_MULT * med and c >= WAVE_FLOOR_USD]
    return [
        ("wave-cost", f"wave {w} costs ${c:.2f}, {c / med:.1f}x the median wave (${med:.2f}) of kind {'+'.join(kind)}")
        for c, w, med, kind in sorted(flagged, key=lambda t: -t[0])
    ]


def metrics_signals(metrics_path):
    """wave-cost and tools-missing signals from metrics.jsonl `session` records; [] when the file is missing."""
    if not metrics_path or not os.path.exists(metrics_path):
        return []
    sessions = _session_records(metrics_path)
    miss = sum(1 for r in sessions if _no_tool_data(r))
    sig = _wave_cost_signals(_wave_costs(sessions), _wave_kinds(sessions))
    n = sum(1 for r in sessions if r.get("agent") != "script")  # script steps run no model
    if n and miss / n > NOTOOLS_SHARE:
        sig.append(("tools-missing", f"{miss} of {n} sessions without tool data"))
    return sig + context_signals(metrics_path)


CTX_SLOW_S = 300  # context step longer than this trips context-slow (owner 2026-11-01: ideal under 300 s, hard limit 600 s)
CTX_RECALL_MIN = 0.3  # modified files found in plan-context.md (owner 2026-11-01: 30% is the bar); judged only with CTX_RECALL_MIN_FILES or more modified files
CTX_RECALL_MIN_FILES = 5


def _context_event_signals(r):
    sig = []
    if not r.get("code_files"):
        sig.append(("context-skipped", "no files named: local model down, index failed or nothing matched; the planner explored alone"))
    if (r.get("secs_total") or 0) > CTX_SLOW_S:
        sig.append(
            (
                "context-slow",
                f"context step took {r['secs_total']} s (limit {CTX_SLOW_S}; index {r.get('secs_index')} s, model {r.get('secs_model')} s)",
            )
        )
    ended = str(r.get("explore_ended") or "")
    if ended and ended != "answer":
        sig.append(
            (
                "context-explore-cut",
                f"explore loop ended by `{ended}` after {r.get('explore_turns')} turns, {r.get('explore_calls')} model calls (slowest {r.get('explore_slowest_call')} s): the file list is partial or the script fallback ran",
            )
        )
    return sig


def _context_recall_signals(r):
    if (r.get("total") or 0) >= CTX_RECALL_MIN_FILES and r["hits"] / r["total"] < CTX_RECALL_MIN:
        return [
            (
                "context-recall",
                f"only {r['hits']} of {r['total']} modified files were in plan-context.md; missed: {', '.join(r.get('missed') or [])[:200]}",
            )
        ]
    return []


def context_signals(metrics_path):
    """Planner-context signals from `context` and `context-recall` event lines of metrics.jsonl. A skipped step is reported as skipped, never as fine."""
    sig = []
    for r in json_lines(metrics_path):
        if r.get("local_model") is False:  # model off for the run (preflight STRATA=0): no context expected, not a fault
            continue
        if r.get("ev") == "context":
            sig += _context_event_signals(r)
        elif r.get("ev") == "context-recall":
            sig += _context_recall_signals(r)
    return sig
