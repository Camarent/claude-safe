#!/usr/bin/env python3
"""Transcript numbers for the stage retro (thresholds agreed with the owner 2026-10-27, practices/orch-pipeline.md "Retro").

    python3 -I /root/.claude/tools/retro/retro_numbers.py [DIR-or-jsonl ...] [--orch .work/S/orch.jsonl] [--out FILE]

DIR defaults to <HOME>/projects (HOME from pipeline/configuration/paths.py). --orch limits the logs to those that started after the stage's first event (orch.jsonl events carry `t`).
Prints `RETRO <signal>: <numbers>` for every tripped signal (or one `RETRO-NUMBERS: nothing tripped` line), then a short table.
Context = input + cache_creation + cache_read tokens of one assistant message (the prompt size of that turn); peak per log.
Cost = ledger.py weighted units. One turn = one message id (Claude Code logs one record per content block)."""

import argparse
import collections
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import (
    DIGEST_TOTAL_RE,
    HOME,
    LEAD_AGENT_EV,
    LEAD_AGENT_UNMATCHED_EV,
    LEAD_EV,
    METRICS_LOG,
    READ_ONLY_FLAG,
    RETRO_BIG_READ_CHARS,
    SESS_LP_CALLS,
    SESS_SEARCH_CALLS,
)
from pipeline.metrics import session_totals
from pipeline.report_marks import retro_block
from pipeline.util import append_jsonl, now

from retro import lead_cost, ledger
from retro.retro_gate_lines import (
    BLOCK_CLASSES as BLOCK_CLASSES,
)
from retro.retro_gate_lines import (
    _count_review_round as _count_review_round,
)
from retro.retro_gate_lines import (
    _gate_consequence as _gate_consequence,
)
from retro.retro_gate_lines import (
    _gate_outcome as _gate_outcome,
)
from retro.retro_gate_lines import (
    _gate_rows as _gate_rows,
)
from retro.retro_gate_lines import (
    _gate_summary as _gate_summary,
)
from retro.retro_gate_lines import (
    _go_part as _go_part,
)
from retro.retro_gate_lines import (
    _has as _has,
)
from retro.retro_gate_lines import (
    _phase_size_summary as _phase_size_summary,
)
from retro.retro_gate_lines import (
    _report_index as _report_index,
)
from retro.retro_gate_lines import (
    _rounds_distribution as _rounds_distribution,
)
from retro.retro_gate_lines import (
    _script_ids as _script_ids,
)
from retro.retro_gate_lines import (
    _veto_part as _veto_part,
)
from retro.retro_gate_lines import (
    block_class as block_class,
)
from retro.retro_gate_lines import (
    blocked_lines as blocked_lines,
)
from retro.retro_gate_lines import (
    gate_lines as gate_lines,
)
from retro.retro_gate_lines import (
    phase_size_lines as phase_size_lines,
)
from retro.retro_gate_lines import (
    prec as prec,
)
from retro.retro_gate_lines import (
    prereview_lines as prereview_lines,
)
from retro.retro_gate_lines import (
    recall_lines as recall_lines,
)
from retro.retro_gate_lines import (
    resolved_lines as resolved_lines,
)
from retro.retro_gate_lines import (
    review_round_lines as review_round_lines,
)
from retro.retro_waves import (
    CTX_RECALL_MIN as CTX_RECALL_MIN,
)
from retro.retro_waves import (
    CTX_RECALL_MIN_FILES as CTX_RECALL_MIN_FILES,
)
from retro.retro_waves import (
    CTX_SLOW_S as CTX_SLOW_S,
)
from retro.retro_waves import (
    NOTOOLS_SHARE as NOTOOLS_SHARE,
)
from retro.retro_waves import (
    WAVE_FLOOR_USD as WAVE_FLOOR_USD,
)
from retro.retro_waves import (
    WAVE_MIN as WAVE_MIN,
)
from retro.retro_waves import (
    WAVE_MULT as WAVE_MULT,
)
from retro.retro_waves import (
    _context_event_signals as _context_event_signals,
)
from retro.retro_waves import (
    _context_recall_signals as _context_recall_signals,
)
from retro.retro_waves import (
    _json_lines as _json_lines,
)
from retro.retro_waves import (
    _no_tool_data as _no_tool_data,
)
from retro.retro_waves import (
    _session_records as _session_records,
)
from retro.retro_waves import (
    _wave_cost_signals as _wave_cost_signals,
)
from retro.retro_waves import (
    _wave_costs as _wave_costs,
)
from retro.retro_waves import (
    _wave_tools as _wave_tools,
)
from retro.retro_waves import (
    context_signals as context_signals,
)
from retro.retro_waves import (
    metrics_signals as metrics_signals,
)
from retro.retro_waves import (
    wave_breakdown as wave_breakdown,
)
from retro.role_lines import GREP_MIN as GREP_MIN
from retro.role_lines import NAV_SHARE as NAV_SHARE
from retro.role_lines import ROLE_ORDER as ROLE_ORDER
from retro.role_lines import _calls as _calls
from retro.role_lines import _role_line as _role_line
from retro.role_lines import role_lines as role_lines
from retro.session_scan import LP_RE as LP_RE
from retro.session_scan import _blocks as _blocks
from retro.session_scan import _count_search as _count_search
from retro.session_scan import _prompt_size as _prompt_size
from retro.session_scan import _result_size as _result_size
from retro.session_scan import _scan_block as _scan_block
from retro.session_scan import scan as scan

LEAD_CTX, AGENT_CTX = 150_000, 100_000
TURN_CAPS = {"dev": 40, "reviewer": 40, "tester": 40, "web-tester": 40, "sec-auditor": 100, "arch-auditor": 100, "ux-reviewer": 100, "architect": 100}
HEAVY = ("sec-auditor", "arch-auditor", "ux-reviewer", "architect")
HEAVY_SHARE, TASK_MULT = 0.40, 3.0
BIG_READS = 3  # trips at this many whole-file Reads of big results per transcript
CENT = 0.005  # digest-stale: USD difference that counts as a mismatch


epoch = ledger.epoch


def explore_signals(who, r):
    """Whole-file Reads of big files, and grep/rg use compared with local.py (code-nav.md)."""
    out = []
    if len(r["big_reads"]) >= BIG_READS:
        top = ", ".join(f"{os.path.basename(f or '?')} {n // 1000}k chars" for f, n in sorted(r["big_reads"], key=lambda x: -x[1])[:3])
        out.append(
            (
                "big-reads",
                f"{who} {len(r['big_reads'])} whole-file Reads above {RETRO_BIG_READ_CHARS // 1000}k chars (top: {top}); use Read offset/limit or scout",
            )
        )
    if r["grep"] >= GREP_MIN and r["nav"] * 2 < r["grep"]:
        out.append(
            ("explore", f"{who} grep/rg {r['grep']} calls vs local.py {r['nav']}; compare: would `local.py nav|find` have answered faster? (code-nav.md)")
        )
    return out


def role_ratios(rows):
    """'dev 2/12 (17%), lead 0/5 (0%)': local.py nav calls / all search calls per role; roles without search calls are left out."""
    agg: dict = {}
    for kind, _, r in rows:
        a = agg.setdefault(kind, [0, 0])
        a[0] += r["nav"]
        a[1] += r["grep"] + r["nav"]
    return ", ".join(f"{k} {a}/{t} ({a / t:.0%})" for k, (a, t) in sorted(agg.items()) if t) or "none"


def explore_ratio(rows):
    """Stage-wide share of first-search calls that went through local.py (it saves tokens, not time: raw grep hits fill the context)."""
    g, n, o = (sum(r[k] for _, _, r in rows) for k in ("grep", "nav", "offload"))
    if g + n >= GREP_MIN and n / (g + n) < NAV_SHARE:
        return [
            (
                "explore-ratio",
                f"local.py find/nav {n} of {g + n} search calls ({n / (g + n):.0%}, goal >= {NAV_SHARE:.0%}), {o} offload calls (judge/review/bulk/pack/code); per role {role_ratios(rows)}; raw grep hits cost context tokens: check the NAV sentence in the prompts, and which roles grep most",
            )
        ]
    return []


def stage_start(orch_path):
    if not orch_path or not os.path.exists(orch_path):
        return 0.0
    ts = [t for t in (r.get("t") for r in _json_lines(orch_path)) if t]
    return min(ts) if ts else 0.0


def _lead_signals(sid, r):
    sig = explore_signals(f"lead session {sid}", r)
    if r["peak_ctx"] > LEAD_CTX:
        sig.append(("context", f"lead peak context {r['peak_ctx'] // 1000}k tokens (> {LEAD_CTX // 1000}k) in session {sid}"))
    return sig


def _agent_signals(kind, meta, r):
    who = f"{kind} '{(meta.get('description') or '')[:40]}'"
    sig = explore_signals(who, r)
    if r["peak_ctx"] > AGENT_CTX:
        sig.append(("context", f"{who} peak context {r['peak_ctx'] // 1000}k tokens (> {AGENT_CTX // 1000}k)"))
    cap = TURN_CAPS.get(kind)
    if cap and r["turns"] > cap:
        sig.append(("turns", f"{who} {r['turns']} turns (> {cap})"))
    return sig


def _cost_shape_signals(total, heavy, by_task):
    sig = []
    if total and heavy / total > HEAVY_SHARE:
        sig.append(("cost-shape", f"audits + architect = {heavy / total:.0%} of weighted tokens (> {HEAVY_SHARE:.0%})"))
    if len(by_task) >= 3:
        med = statistics.median(by_task.values())
        for k, v in sorted(by_task.items(), key=lambda kv: -kv[1]):
            if med and v > TASK_MULT * med:
                sig.append(("cost-shape", f"{k} costs {v / med:.1f}x the median task"))
    return sig


def _before(r, since):
    """True when the transcript's first event is older than since (a cut-off of 0 keeps everything)."""
    return bool(since and r["first"] and r["first"] < since)


def _with_session(r, rec):
    """-> r with the stage and the SESS_* call counts of its metrics session record REC; r unchanged when REC is None or an old line lacks the keys."""
    if rec:
        r["stage"] = rec.get("stage") or ""
        for k in (SESS_LP_CALLS, SESS_SEARCH_CALLS):
            if k in rec:
                r[k] = rec[k]
    return r


def _add_lead(sid, lead, since, rows, sig, sess):
    """-> units of the lead log, or 0.0 when it is older than since (it still owns its in-stage subagents)."""
    r = _with_session(scan(lead), sess.get(sid))
    if _before(r, since):  # an old lead still owns its in-stage subagents
        return 0.0
    rows.append(("lead", "-", r))
    sig.extend(_lead_signals(sid, r))
    return r["units"]


def analyse(paths, since=0.0, sids=None, sess=None):
    """-> (signals, rows, total units). SESS: metrics session records by sid; a headless session's lead row takes its stage and call counts."""
    sig: list[tuple[str, str]] = []
    rows: list[tuple[str, str, dict]] = []
    total, heavy = 0.0, 0.0
    by_task: dict = {}
    sess = sess or {}
    for sid, lead, agents in ledger.find_sessions(paths, sids):
        if lead:
            total += _add_lead(sid, lead, since, rows, sig, sess)
        for path, meta in agents:
            r = scan(path)
            if _before(r, since):
                continue
            kind = meta.get("agentType") or "?"
            rows.append((kind, meta.get("description") or "", r))
            total += r["units"]
            heavy += r["units"] if kind in HEAVY else 0.0
            sig.extend(_agent_signals(kind, meta, r))
            key = ledger.task_key(meta.get("description"))
            if key:
                by_task[key] = by_task.get(key, 0.0) + r["units"]
    sig.extend(explore_ratio(rows))
    sig.extend(_cost_shape_signals(total, heavy, by_task))
    return sig, rows, total


COLLAPSED_SIGNALS = ("explore",)  # one line per session otherwise: render one line with the count


def collapse(sig):
    """Repeated per-session lines of a COLLAPSED_SIGNALS name -> one line: 'N sessions (first: ...)' at the first one's place."""
    counts = collections.Counter(n for n, _ in sig if n in COLLAPSED_SIGNALS)
    out, shown = [], set()
    for n, t in sig:
        if n not in COLLAPSED_SIGNALS:
            out.append((n, t))
        elif n not in shown:
            shown.add(n)
            out.append((n, f"{counts[n]} sessions (first: {t})"))
    return out


def render(sig, rows, total):
    out = [*(f"RETRO {n}: {t}" for n, t in collapse(sig)), *retro_block(collapse(sig))] or ["RETRO-NUMBERS: nothing tripped"]
    out.append(f"-- {len(rows)} transcript(s), total {total / 1000:.1f}k weighted units; top 8 by cost (kind, description, turns, peak context, units):")
    for kind, desc, r in sorted(rows, key=lambda x: -x[2]["units"])[:8]:
        out.append(f"   {kind:<13} {desc[:40]:<40} {r['turns']:>4} turns  {r['peak_ctx'] // 1000:>4}k ctx  {r['units'] / 1000:>7.1f}k")
    return "\n".join(out)


def _stage_zero(reason):
    """-> the stage's LEAD-COST line when it has no cost: $0.00 with the reason."""
    return f"LEAD-COST stage: $0.00, reason: {reason}"


def _stage_lead_lines(a):
    """LEAD-COST lines for the stage: leads (not the stage's headless sessions) inside the stage's time window, then the whole-session line.
    Never []: without cost one line says why (`no orch`, `no window`, `no lead turns`)."""
    if not a.orch:
        return [_stage_zero("no orch")]
    lo, hi = lead_cost.window([a.orch])
    if not hi:
        return [_stage_zero("no window")]
    paths = lead_cost.lead_paths(a.paths)
    lines = lead_cost.lead_lines(paths, lo, hi)
    if not lines:
        return [_stage_zero("no lead turns")]
    days = lead_cost.lead_day_lines(paths, lo, hi)
    inside = [p for p in paths if lead_cost.analyse_lead(p, lo, hi)["turns"]]
    whole = lead_cost.whole_session(inside)
    tail = f"; unmatched {whole['unmatched']}" if whole["unmatched"] else ""
    total = whole["lead_usd"] + whole["agent_usd"]
    return [
        *lines,
        *days,
        (
            f"LEAD-COST whole session: ${total:.2f} incl. {whole['agents']} subagent log(s) "
            f"(leads ${whole['lead_usd']:.2f} + subagents ${whole['agent_usd']:.2f}){tail}"
        ),
    ]


def digest_check(metrics_path, digest_path):
    """-> [("digest-stale", text)] when the sessions/USD in retro-digest.md differ from the `session` rows of metrics.jsonl (digest taken too early or without ops); [] when equal or a file is missing."""
    if not (metrics_path and digest_path and os.path.exists(metrics_path) and os.path.exists(digest_path)):
        return []
    with open(digest_path, encoding="utf-8", errors="replace") as fh:
        m = re.search(DIGEST_TOTAL_RE, fh.read())
    n, usd = session_totals(metrics_path)
    if m and (int(m.group(1)) != n or abs(float(m.group(2)) - usd) >= CENT):
        return [
            (
                "digest-stale",
                f"retro-digest.md has {m.group(1)} sessions ${m.group(2)}, metrics.jsonl has {n} sessions ${usd:.2f}; rerun `ops_steps.py digest` at retro time",
            )
        ]
    return []


def _stage_window(orch_path):
    """-> (lo, hi) time window of the stage from its orchestrator log; (0.0, 0.0) without one."""
    return lead_cost.window([orch_path]) if orch_path else (0.0, 0.0)


def _read_metrics(metrics_path):
    """-> the rows of metrics.jsonl; [] when the file is missing."""
    return _json_lines(metrics_path) if os.path.exists(metrics_path) else []


def _stage_of(rows):
    """-> the stage name of the first metrics row that has one, or ''."""
    return next((r.get("stage") for r in rows if r.get("stage")), "")


def lead_rows(metrics_path, orch_path, paths):
    """Append one `lead` event per lead session of the stage window to metrics.jsonl (once per sid); -> the rows written."""
    lo, hi = _stage_window(orch_path)
    if not (metrics_path and hi):
        return []
    old = _read_metrics(metrics_path)
    known = {r.get("sid") for r in old if r.get("ev") == LEAD_EV}
    stage = _stage_of(old)
    out = []
    for p in lead_cost.lead_paths(paths):
        sid, r = os.path.basename(p)[:-6], lead_cost.analyse_lead(p, lo, hi)
        if r["turns"] and sid not in known:
            out.append(
                {"ev": LEAD_EV, "ts": now(), "stage": stage, "sid": sid, "turns": r["turns"], "cost_usd": round(sum(r["usd"].values()), 4), "usd": r["usd"]}
            )
    for rec in out:
        append_jsonl(metrics_path, rec)
    return out


def _new_unmatched(old, count):
    """True when COUNT > 0 and metrics rows OLD do not already hold a `lead-agent-unmatched` event with that count."""
    return bool(count) and not any(r.get("ev") == LEAD_AGENT_UNMATCHED_EV and r.get("count") == count for r in old)


def lead_agent_events(metrics_path, orch_path, paths):
    """Append one `lead-agent` event per agent a lead spawned inside the stage window (once per lead sid and agent), and a `lead-agent-unmatched` count when some logs could not be tied to the window; -> the rows written."""
    lo, hi = _stage_window(orch_path)
    if not (metrics_path and hi):
        return []
    old = _read_metrics(metrics_path)
    known = {(r.get("sid"), r.get("agent")) for r in old if r.get("ev") == LEAD_AGENT_EV}
    stage = _stage_of(old)
    rows, unmatched = lead_cost.lead_agent_rows(paths, lo, hi)
    out = [{"ev": LEAD_AGENT_EV, "ts": now(), "stage": stage, **r} for r in rows if (r["sid"], r["agent"]) not in known]
    if _new_unmatched(old, unmatched):
        out.append({"ev": LEAD_AGENT_UNMATCHED_EV, "ts": now(), "stage": stage, "count": unmatched})
    for rec in out:
        append_jsonl(metrics_path, rec)
    return out


def _sessions_by_stage(metric_rows, first_stage):
    """Metrics session records (rows already read from metrics.jsonl) per stage: the roles with no transcript take their sessions and cost from them."""
    sessions: dict = {}
    for r in metric_rows:
        if r.get("ev") == "session":
            sessions.setdefault(r.get("stage") or first_stage, []).append(r)
    return sessions


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*", default=[os.path.join(HOME, "projects")])
    ap.add_argument("--orch", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--metrics", default="", help="metrics.jsonl for the per-wave breakdown (default: next to --orch)")
    ap.add_argument("--verdict", action="store_true", help="print `VERDICT: DONE` first (script step reports)")
    ap.add_argument(READ_ONLY_FLAG, action="store_true", help="print only: do not append lead rows to metrics.jsonl")
    a = ap.parse_args(argv)
    m = a.metrics or (os.path.join(os.path.dirname(a.orch), METRICS_LOG) if a.orch else "")
    metric_rows = _read_metrics(m)
    sess = {str(r["sid"]): r for r in metric_rows if r.get("ev") == "session" and r.get("sid")}
    sig, rows, total = analyse(a.paths, stage_start(a.orch), ledger.metrics_sids(m), sess)
    if not a.read_only:
        lead_rows(m, a.orch, a.paths)
        lead_agent_events(m, a.orch, a.paths)
    digest = os.path.join(os.path.dirname(m), "retro", "retro-digest.md") if m else ""
    text = render(sig + metrics_signals(m) + digest_check(m, digest), rows, total)
    first_stage = _stage_of(metric_rows)
    by_stage: dict = {first_stage: []}  # the first stage always gets its role lines, even with no rows
    for kind, desc, r in rows:  # each row labelled with its own session's stage; rows without one get the first stage of metrics.jsonl
        by_stage.setdefault(r.get("stage") or first_stage, []).append((kind, desc, r))
    text = "\n".join(
        [
            text,
            *role_lines(by_stage, _sessions_by_stage(metric_rows, first_stage)),
            *_stage_lead_lines(a),
            *wave_breakdown(m),
            *prereview_lines(a.orch),
            *review_round_lines(a.orch),
            *gate_lines(a.orch),
            *resolved_lines(a.orch),
            *blocked_lines(a.orch),
            *recall_lines(m),
            *phase_size_lines(m),
        ]
    )
    if a.verdict:
        print("VERDICT: DONE")
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)  # the stage's retro/ dir may not exist yet
        with open(a.out, "w") as f:
            f.write(text + "\n")
        print(f"retro numbers written to {a.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
