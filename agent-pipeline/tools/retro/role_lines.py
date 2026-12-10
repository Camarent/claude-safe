"""Role lines for the stage retro: per stage and role, sessions, cost, search calls, lp calls and the nav share (code-nav.md).

`retro_numbers.py` re-exports `role_lines` and reads the thresholds below; this module imports nothing from it (no cycle).
"""

from pipeline.configuration import SESS_LP_CALLS, SESS_SEARCH_CALLS

GREP_MIN = 10  # grep/rg calls in one transcript before the local.py comparison matters
NAV_SHARE = 0.3  # goal: at least this share of search calls (local.py vs grep) goes through local.py
ROLE_ORDER = ("dev", "reviewer", "architect", "sec-auditor", "arch-auditor", "lead")  # roles always shown by role_lines; other agent kinds follow when present


def _calls(r):
    """-> (search calls, lp calls) of one row. Session keys (SESS_SEARCH_CALLS, SESS_LP_CALLS) first; then row['search'] for search; old rows fall back to grep + nav and nav."""
    if SESS_SEARCH_CALLS in r:
        search = r[SESS_SEARCH_CALLS]
    elif "search" in r:
        search = r["search"]
    else:
        search = r["grep"] + r["nav"]
    lp = r[SESS_LP_CALLS] if SESS_LP_CALLS in r else r["nav"]
    return search, lp


def _cost(r):
    """cost_usd of one metrics session record as a float; 0.0 when missing or not a number."""
    try:
        return float(r.get("cost_usd") or 0)
    except (TypeError, ValueError):
        return 0.0


def _role_line(stage, kind, n, units, search, lp, source=None):
    """One role line: sessions, cost, search and lp calls, nav share; the goal flag when the share is under NAV_SHARE on GREP_MIN calls.
    source="metrics": units is the summed cost_usd of the metrics session records (no transcript): printed as dollars, line ends with the source."""
    share = lp / search if search else None
    flag = f" <{NAV_SHARE:.0%} goal" if share is not None and search >= GREP_MIN and share < NAV_SHARE else ""
    share_txt = "n/a" if share is None else f"{share:.0%}"
    cost_txt = f"cost ${units:.2f}" if source else f"cost {units / 1000:.1f}k units"
    tail = f", source {source}" if source else ""
    return f"RETRO-ROLE {stage or '?'} {kind:<13} sessions {n}, {cost_txt}, search {search}, lp {lp}, nav share {share_txt}{flag}{tail}"


def role_lines(rows_by_stage, sessions_by_stage=None):
    """Per stage and role one line (ROLE_ORDER roles always; other kinds when present): sessions, cost, search calls, lp calls, nav share. Rows are (kind, desc, counts).
    A ROLE_ORDER role with no transcript rows takes its sessions and cost from the stage's metrics session records (sessions_by_stage, dicts with agent and cost_usd)."""
    sessions_by_stage = sessions_by_stage or {}
    out = []
    for stage in dict.fromkeys([*rows_by_stage, *sessions_by_stage]):
        agg: dict = {}
        for kind, _, r in rows_by_stage.get(stage, []):
            search, lp = _calls(r)
            a = agg.setdefault(kind, [0, 0.0, 0, 0])
            a[0] += 1
            a[1] += r.get("units", 0.0)
            a[2] += search
            a[3] += lp
        metrics = sessions_by_stage.get(stage, [])
        kinds = [*ROLE_ORDER, *sorted(k for k in agg if k not in ROLE_ORDER)]
        for kind in kinds:
            if kind not in agg and kind in ROLE_ORDER:
                ss = [r for r in metrics if r.get("agent") == kind]
                if ss:
                    cost = sum(_cost(r) for r in ss)
                    out.append(_role_line(stage, kind, len(ss), cost, 0, 0, source="metrics"))
                    continue
            n, units, search, lp = agg.get(kind, [0, 0.0, 0, 0])
            out.append(_role_line(stage, kind, n, units, search, lp))
    return out
