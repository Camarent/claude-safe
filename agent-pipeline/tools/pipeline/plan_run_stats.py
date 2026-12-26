"""Explore-loop metric fields of plan.py run (plan_run re-exports explore_stats)."""

import sys


def explore_stats() -> dict:
    """Per-call numbers of the explore loop just run (agent_files.STATS) as `explore_*` metric fields; {} when it did not run."""
    st = getattr(sys.modules.get("agent_files"), "STATS", None)
    if not st or not st.get("ended"):
        return {}
    return {"explore_" + k: (round(v, 1) if isinstance(v, float) else v) for k, v in st.items()}
