"""Run-limit, review and fixer settings of PROJECT_DEFAULTS: the fixer pause hook, the task limits and the review entries.
Moved out of limits.py to keep it under LINE_LIMIT."""

from .backlog_loop import BACKLOG_LOOP_DEFAULT, BACKLOG_LOOP_KEY
from .limits import PREREVIEW_SKIP_REVIEWER

# fixer settings (the `fixer` PROJECT_DEFAULTS entry, read by the fixer pause hook)
FIXER_ENABLED_DEFAULT = True  # the `fixer` setting's `enabled` default: the fixer session runs on a paused driver's open asks
FIXER_MAX_RUNS_DEFAULT = 2  # the `fixer` setting's `max_runs` default: fixer sessions per open ask before the lead is asked
FIXER_MAX_RESTARTS_DEFAULT = (
    2  # the `fixer` setting's `max_restarts` default: relaunches of a crashed driver before the run stops blocked; a lead retry resets the count
)
FIXER_MAX_EXTRA_DEFAULT = 1  # the `fixer` setting's `max_extra_attempts` default: fixer sessions with another approach after a failed or needs-lead run, per block since the newest lead retry; 0 = none
FIXER_KEY = "fixer"  # the PROJECT_DEFAULTS key of the fixer settings
FIXER_ENABLED_KEY = "enabled"  # the `fixer` setting's key: false switches the pause hook off
FIXER_MAX_RUNS_KEY = "max_runs"  # the `fixer` setting's key: fixer sessions per open ask
FIXER_MAX_RESTARTS_KEY = "max_restarts"  # the `fixer` setting's key: relaunches of a crashed driver per run
FIXER_MAX_EXTRA_KEY = "max_extra_attempts"  # the `fixer` setting's key: fixer sessions with another approach after a failed or needs-lead run

# the limit and review-run entries of PROJECT_DEFAULTS; defaults.py merges this dict in
LANG_ALLOW_KEY = "lang_allow"  # pipeline.json: language slug (LANG_MARKERS) -> Bash patterns a session may also run in a repo of that language; {} = none
PLAN_GAP_FIX_KEY = "plan_gap_fix"  # gaps left after the fix round of a plan review get one more fix step for just these gaps; false = the plan ends with them
__project_defaults__: dict = {
    PLAN_GAP_FIX_KEY: True,
    LANG_ALLOW_KEY: {"go": ["go *", "gofmt *", "golangci-lint *"]},
    "max_tasks": 30,  # the task-limit rule (plan_limit_rule.limit_rule_text): a phase may plan at most this many tasks not yet started; more work goes into phases (Plan.md) or a second stage. Tasks that have started and fix tasks of a fix round do not count
    "phase_size": 20,  # the task-limit rule (plan_limit_rule.limit_rule_text): a stage outside a phases/ folder may plan at most this many tasks not yet started (plan check); above it the plan goes into phases. max_tasks still applies to it
    "findings_fix_rounds": 2,  # most fix rounds one pr-ready FAIL on code-scanning findings may start before the task is BLOCKED
    "prereview_skip": PREREVIEW_SKIP_REVIEWER,  # a skipped local pre-review (diff too big, no diff, server problem): "reviewer" = the paid reviewer reviews, the skip is logged; "ask_main" = the lead decides
    "reviewer_env": [],  # env var names the reviewer session gets (from os.environ, else test_env): a list of names, or REVIEWER_ENV_GATE = the whole test_env of the gates; [] = none
    "checks_optional": [],  # CI check run names a red result of which does not block pr-ready (e.g. ["codecov/patch"]); [] = every check run blocks
    BACKLOG_LOOP_KEY: BACKLOG_LOOP_DEFAULT,  # the unattended backlog.md loop settings: {"sender", "replans", "retry_sessions", "resume_max"}; a project value replaces the whole object
    "pipeline_install_check": None,  # command the driver runs after each phase merge, before the next phase; a failure blocks the stage; None = no check
    "pipeline_install_sync": None,  # command the driver runs when pipeline_install_check fails, then the check again ({work_branch} as in the check); still failing or a failed sync blocks; None = no sync
    "fixer": {
        "enabled": FIXER_ENABLED_DEFAULT,
        "max_runs": FIXER_MAX_RUNS_DEFAULT,
        "max_restarts": FIXER_MAX_RESTARTS_DEFAULT,
        "max_extra_attempts": FIXER_MAX_EXTRA_DEFAULT,
    },  # {"enabled": bool, "max_runs": int, "max_restarts": int, "max_extra_attempts": int}: the fixer pause hook; enabled false = the driver exits blocked as before; max_runs = fixer sessions per open ask; max_restarts = relaunches of a crashed driver; max_extra_attempts = sessions with another approach after a failed or needs-lead run
}

# failing test ids of a qrun output (audit/gate_failures.py)
QRUN_FAIL_HEAD_RE = r"(?m)^FAIL exit \d+ \(log: (.*)\)$"  # qrun's head line of a failing run (group 1 = its full log): not a test id
QRUN_CUT_MARK = "more lines in"  # qrun's cut line of a failing run, `... N more lines in <log>`: the cut output lacks ids, the full log has them
