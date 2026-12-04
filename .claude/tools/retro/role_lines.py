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


def _role_line(stage, kind, n, units, search, lp):
    """One role line: sessions, cost, search and lp calls, nav share; the goal flag when the share is under NAV_SHARE on GREP_MIN calls."""
    share = lp / search if search else None
    flag = f" <{NAV_SHARE:.0%} goal" if share is not None and search >= GREP_MIN and share < NAV_SHARE else ""
    share_txt = "n/a" if share is None else f"{share:.0%}"
    return f"RETRO-ROLE {stage or '?'} {kind:<13} sessions {n}, cost {units / 1000:.1f}k units, search {search}, lp {lp}, nav share {share_txt}{flag}"


def role_lines(rows_by_stage):
    """Per stage and role one line (ROLE_ORDER roles always; other kinds when present): sessions, cost, search calls, lp calls, nav share. Rows are (kind, desc, counts)."""
    out = []
    for stage, rows in rows_by_stage.items():
        agg: dict = {}
        for kind, _, r in rows:
            search, lp = _calls(r)
            a = agg.setdefault(kind, [0, 0.0, 0, 0])
            a[0] += 1
            a[1] += r.get("units", 0.0)
            a[2] += search
            a[3] += lp
        kinds = [*ROLE_ORDER, *sorted(k for k in agg if k not in ROLE_ORDER)]
        for kind in kinds:
            n, units, search, lp = agg.get(kind, [0, 0.0, 0, 0])
            out.append(_role_line(stage, kind, n, units, search, lp))
    return out
