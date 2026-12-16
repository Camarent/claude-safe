"""Plan check: a `done_when` or acceptance line must not run the project's full gate command.

The full gate takes longer than the 540 s script timeout, so a task that runs it cannot finish inside one agent run. The gate commands are the `cmd` values of the project's `gates`, `gates_merge` and `gates_final` lists (all_gates_of). Nothing new is configured here.
"""

from .configuration import all_gates_of
from .plan_rules_done import QUOTED_RE


def _outside_quotes(start: int, spans) -> bool:
    """True when the match starting at START is not inside a quoted span SPANS (a decoy in a grep argument)."""
    return not any(s <= start < e for s, e in spans)


def full_gate_problem(line: str, cfg) -> str | None:
    """-> the error text when LINE runs a gate command of CFG outside quotes, else None. The text names the tier commands that fit the 540 s timeout."""
    spans = [m.span() for m in QUOTED_RE.finditer(line)]
    for gate in all_gates_of(cfg):
        cmd = gate["cmd"]
        start = line.find(cmd)
        while start != -1:
            if _outside_quotes(start, spans):
                return (
                    f"runs the full gate `{gate['name']}` ({cmd}): it takes longer than the 540 s script timeout. "
                    "Name a tier command instead: one test file (`scripts/dev.sh pytest <file>`) or the unit tier, "
                    "and leave the full gate to the driver"
                )
            start = line.find(cmd, start + 1)
    return None
