"""The architect step that turns a failed check or audit into fix tasks: the fix plan of a stage."""

import os

from .briefs import leads_for, read_head, tail
from .briefs_text import BASH_NOTE
from .configuration import (
    BLOCKED,
    DONE,
    PLAN_CONTEXT_FILE,
    REQUEST_FILE,
    STALE_REPORT_NOTE,
    STALE_RETRY_STEP,
    TASKS_FILE,
    WORK_DIR,
    allowed,
    tool_cmd,
)
from .configuration.verdicts import ARCHITECT
from .entry import name_of_stage
from .fix_class import class_clause, entries_clause
from .phase_context import brief_digest
from .steps_phase import step
from .util import read_text

FIX_CITE_NOTE = (
    " Tasks and docs that move code cite it by symbol, never by file:line: a line cite goes stale when the code moves (a stale line cite failed pr-ready)."
)


def fix_step(a, tasks, sid, reports, what, key, why) -> dict:
    """Architect step that turns a failed check into fix tasks: appended to TASKS.md with a `Depends:` line per task file,
    then run by the normal dispatch (dev -> reviewer -> merger)."""
    stage = a.stage
    stage_dir = os.path.join(a.dir, WORK_DIR, stage)
    req = read_text(os.path.join(stage_dir, REQUEST_FILE))
    digest = f" Digest of the request and the plan context (1 KB): {brief_digest(req, read_text(os.path.join(stage_dir, PLAN_CONTEXT_FILE)))}" if req else ""
    return step(
        sid,
        "architect",
        None,
        f"Stage {stage}: {what} Reports: {', '.join(reports)}. Split what is wrong into fix tasks exactly as you plan a stage: append the entries "
        f"to the `## Tasks` section of .work/{stage}/{TASKS_FILE} in the format it already uses (task numbers after the last existing one, "
        f"the driver chooses models, every task starts on Haiku), write the task-N.md files, and give each fix task file a "
        f"`Depends:` line naming the task ids it needs (`Depends: none` when it is independent). Do not touch existing rows. Skip nits. "
        f"Every fix task file gets the header line `Audit-fix: yes` (the arch audit then never counts it as the stage's e2e task). "
        f"If the report shows the tool or environment failed (browser did not start, server unreachable, toolchain missing) "
        f"and not a defect in the change, plan nothing and reply BLOCKED."
        + class_clause(a.dir)
        + entries_clause(a.dir, stage)
        + digest
        + STALE_REPORT_NOTE.format(retry=f"{tool_cmd('orch.py')} retry {name_of_stage(stage)} --step {STALE_RETRY_STEP}")
        + FIX_CITE_NOTE
        + BASH_NOTE
        + leads_for(a, key, " ".join(read_head(a, os.path.basename(r), 500) for r in reports))
        + tail(a, "{rid}", allowed(DONE, BLOCKED), "a 3-line summary naming the new tasks", ARCHITECT),
        {DONE},
        None,
        why,
    )
