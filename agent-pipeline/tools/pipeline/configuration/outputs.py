"""The files a vibe dev run may never write, even when its task's Outputs line lists them (vibe_outputs.protected_output): driver state, plan, task, verdict and report files."""

from .env import GUARD_LOG_FILE, LOCAL_CONFIG_FILE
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
from .limits import (
    ACCEPTANCE_FILE,
    ACCEPTANCE_REVIEW_FILE,
    LINK_BASE_FILE,
    MAIN_BASE_FILE,
    PLAN_NOTES_FILE,
    PLAN_REVIEW_GAPS_FILE,
    PLAN_REVIEW_REPORT_FILE,
    SLOW_SUITE_FILE,
    VIBE_REFUSAL_LOG,
)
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
    LOCAL_CONFIG_FILE,
    SLOW_SUITE_FILE,
    LINK_BASE_FILE,
    MAIN_BASE_FILE,
    VIBE_REFUSAL_LOG,
)  # driver state, plan and review files a vibe run may not write by name, even when its task Outputs line names them
OUTPUT_PROTECTED_RES = (
    TASK_FILE_RE,
    VERDICT_FILE_RE,
    AUDIT_FILE_RE,
    SCOPE_FILE_RE,
    TASKGATES_FILE_RE,
    r"^acceptance-timings-.*\.log$",  # ACCEPTANCE_TIMINGS_LOG
    r"^fix-.*\.md$",  # FIX_REPORT_NAME
)  # the same, by file name pattern: task files, verdict, audit, scope and task gate reports, and the timing and fix report names
OUTPUT_EXEMPT_NAMES = (
    ("ENV_REPORT_FILE", "env var name holding a path, not a file name"),
    ("ENV_GUARD_LOG", "env var name holding a path, not a file name"),
    ("ENV_LEAD_LOG", "env var name holding a path, not a file name"),
    ("PROJECT_FILE", "pipeline.json: project settings the dev may edit in the repo"),
    ("GITIGNORE_FILE", ".gitignore: tracked repo file the dev may edit"),
    ("GITATTRIBUTES_FILE", ".gitattributes: tracked repo file the dev may edit"),
    ("CLAUDE_FILE", "CLAUDE.md: project notes file the dev may edit"),
    ("KNIP_CONFIG_FILE", "knip config: tracked repo file the dev may edit"),
    ("FRONT_PKG_FILE", "package.json: tracked repo file the dev may edit"),
    ("AFFECTED_SKIP_FILE", "conftest.py: test support file the dev may edit"),
    ("SQUASH_MSG_FILE", "git's own file in the git dir, not a worktree path"),
    ("COV_GATE_NAME", "gate name, not a file name"),
    ("SERVE_DIR_NAME", "folder name, not a file name"),
    ("DRIVER_CMD_NAME", "command name, not a file name"),
    ("PYTEST_NAME", "test runner name, not a file name"),
    ("RULES_FILE", "AGENTS.md: repo rules file the dev may edit"),
)  # bare file name constants that are no driver state: name, one-line reason (the guard test checks each)
