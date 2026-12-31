"""The retro phases of the stage graph: the last steps of a stage (retro numbers, feature problems file, cost digest)."""

import os
import shlex

from .briefs import tail
from .configuration import BLOCKED, DONE, FAIL, MODEL_HAIKU, TASKS_FILE, allowed, lead_logs, project, tool_cmd
from .configuration.verdicts import OPS
from .plan_files import is_finish_phase
from .steps_phase import ops_as_script, run_phase, step
from .util import paths


def retro_phases(a, evs, n):
    """Last, always: the numbers (script, no model) and a Haiku cost digest for the main-session retro (a failure does not stop the stage)."""
    r = run_phase(
        a,
        evs,
        [
            step(
                "retro-numbers",
                "script",
                None,
                f"{tool_cmd('retro/retro_numbers.py')} --verdict --orch .work/{a.stage}/orch.jsonl --out .work/{a.stage}/retro/retro-numbers.md",
                {DONE, FAIL},
                None,
                "stage end: transcript numbers for the retro",
            )
        ],
        n,
    )
    if r:
        return r
    if is_finish_phase(os.path.join(paths(a)[0], TASKS_FILE)):  # the closing phase: one problems file over all phases for the lead
        r = run_phase(
            a,
            evs,
            [
                step(
                    "feature-retro",
                    "script",
                    None,
                    f"{tool_cmd('retro/feature_retro.py')} --feature-dir .work/{os.path.dirname(os.path.dirname(a.stage))} --out .work/{a.stage}/feature-problems.md"
                    + "".join(f" --lead-log {shlex.quote(p)}" for p in lead_logs(a.dir)),
                    {DONE, FAIL},
                    None,
                    "feature end: tripped retro signals of all phases in one file",
                )
            ],
            n,
        )
        if r:
            return r
    return run_phase(
        a,
        evs,
        [
            ops_as_script(
                a,
                project(a.dir),
                step(
                    "retro-digest",
                    "ops",
                    MODEL_HAIKU,
                    f"Stage {a.stage}: cost digest for the retro. Read .work/{a.stage}/orch.jsonl, .work/{a.stage}/metrics.jsonl, .work/{a.stage}/retro/retro-numbers.md (it already holds the metrics; do not run wave.py). "
                    f"Write .work/{a.stage}/retro/retro-digest.md (max 25 lines, facts only, no advice): cost per agent and model; the 5 costliest sessions with task and verdict; retries, ladder (blocked) sessions and their cost; steps that ran without producing work (BLOCKED, skipped); "
                    f"any agent that ran on a different model than its frontmatter default; the LEAD-COST lines of retro-numbers.md copied as they are (lead cost by token kind, gaps, cache rewrites)."
                    + tail(a, "{rid}", allowed(DONE, BLOCKED), "the 3 costliest lines", OPS),
                    {DONE, BLOCKED, FAIL},  # a failed digest never blocks the stage: the retro reads what it can
                    None,
                    "stage end: cost digest for the retro",
                ),
                "digest",
            )
        ],
        n,
    )
