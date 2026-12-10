"""The files a vibe dev run may never write, even when its task's Outputs line lists them (vibe_outputs.protected_output): driver state, plan, task, verdict and report files."""

from .env import GUARD_LOG_FILE
from .layout import (
    AUDIT_FILE_RE,
    BASE_FILE,
    BLOCKED_FILE,
    CHAIN_FILE,
    FEATURE_HANDOFF_FILE,
    GAPS_FILE,
    METRICS_LOG,
    ORCH_LOG,
    PLAN_CONTEXT_FILE,
    PLAN_DONE_STATE_FILE,
    PLAN_FILE,
    PREFLIGHT_MARKER,
    REQUEST_FILE,
    SCOPE_FILE_RE,
    TASK_FILE_RE,
    TASKGATES_FILE_RE,
    TASKS_FILE,
    VERDICT_FILE_RE,
)
from .limits import ACCEPTANCE_FILE, ACCEPTANCE_REVIEW_FILE, PLAN_NOTES_FILE, PLAN_REVIEW_GAPS_FILE, PLAN_REVIEW_REPORT_FILE
from .tuning import DENIAL_LOG_NAME, MERGE_RESIDUE_FILE, PGID_FILE_NAME
from .verdicts import FEATURE_LOCK

OUTPUT_PROTECTED_NAMES = (
    PLAN_FILE,
    REQUEST_FILE,
    PLAN_CONTEXT_FILE,
    TASKS_FILE,
    PLAN_DONE_STATE_FILE,
    ORCH_LOG,
    METRICS_LOG,
    PREFLIGHT_MARKER,
    BLOCKED_FILE,
    GAPS_FILE,
    BASE_FILE,
    PGID_FILE_NAME,
    DENIAL_LOG_NAME,
    MERGE_RESIDUE_FILE,
    GUARD_LOG_FILE,
    ACCEPTANCE_FILE,
    ACCEPTANCE_REVIEW_FILE,
    PLAN_REVIEW_REPORT_FILE,
    PLAN_REVIEW_GAPS_FILE,
    FEATURE_LOCK,
    CHAIN_FILE,
    FEATURE_HANDOFF_FILE,
    PLAN_NOTES_FILE,
)  # driver state, plan and review files a vibe run may not write by name, even when its task Outputs line names them
OUTPUT_PROTECTED_RES = (
    TASK_FILE_RE,
    VERDICT_FILE_RE,
    AUDIT_FILE_RE,
    SCOPE_FILE_RE,
    TASKGATES_FILE_RE,
)  # the same, by file name pattern: task files, verdict, audit, scope and task gate reports
