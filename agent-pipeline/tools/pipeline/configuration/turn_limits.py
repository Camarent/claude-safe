"""The settings of the turn caps that turn_caps.py works out, with their project defaults (gathered into PROJECT_DEFAULTS through `__project_defaults__`).

How the numbers were found: docs/modules/settings-internal.md. The defaults of the auditors are in audit.py, those of the examiner in entry_flow.py."""

from .entry_flow import EXAMINER_TURNS_KEY

AUDITOR_TURNS_KEY = "auditor_max_turns"  # base cap of an auditor session
AUDITOR_RERUN_TURNS_KEY = "auditor_escalate_max_turns"  # base cap of the Opus rerun after an auditor ESCALATE
REVIEWER_TURNS_KEY = "reviewer_max_turns"  # base cap of a reviewer session, 0 = no cap
TURN_CAP_LINES_KEY = "turn_cap_lines"  # the cap grows by one step per this many changed lines, 0 = it never grows
TURN_CAP_STEP_KEY = "turn_cap_step"  # turns of one step
TURN_CAP_MAX_KEY = "turn_cap_max"  # no cap is above this, whatever its base and the change; 0 = no maximum
TURN_KEYS = (  # each is a count of 0 or more (project._check_turn_caps)
    AUDITOR_TURNS_KEY,
    AUDITOR_RERUN_TURNS_KEY,
    REVIEWER_TURNS_KEY,
    EXAMINER_TURNS_KEY,
    TURN_CAP_LINES_KEY,
    TURN_CAP_STEP_KEY,
    TURN_CAP_MAX_KEY,
)
TURN_WARN_SHARE = 0.75  # share of the cap at which the session is told to write its report
TURN_WARN_EVENT = "PostToolBatch"  # hook event of the warning: once per turn, after all its tool calls, also when each was refused
EV_TURN_LIMIT = "turn_limit"  # orch.jsonl: the session of a dispatch reached the warning of its turn cap or was cut at it (id)
UNFINISHED_KEY = "unfinished"  # report event field: true when the parts under UNCHECKED_KEY were left because of the turn cap
FILE_CLOCK_SLACK_S = 1.0  # a file or commit this much older than the start of a session still counts as made in it: the clocks tick apart
GENERATED_ATTRIBUTE = "linguist-generated"  # the .gitattributes attribute that marks a generated file for review tools

__project_defaults__: dict = {
    REVIEWER_TURNS_KEY: 40,  # the base of the auditors: 2 of 2362 reviews took more
    TURN_CAP_LINES_KEY: 1000,
    TURN_CAP_STEP_KEY: 5,
    TURN_CAP_MAX_KEY: 100,
}
