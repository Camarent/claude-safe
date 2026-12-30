"""The settings of the turn caps that turn_caps.py works out, with their project defaults (gathered into PROJECT_DEFAULTS through `__project_defaults__`).

How the numbers were found: docs/modules/settings.md. The base caps of the auditors are in audit.py, those of the examiner and the probe in entry_flow.py."""

REVIEWER_TURNS_KEY = "reviewer_max_turns"  # `claude --max-turns` of a reviewer session for a small change, 0 = no cap
TURN_CAP_LINES_KEY = "turn_cap_lines"  # the cap grows by one step per this many changed lines, 0 = it never grows
TURN_CAP_STEP_KEY = "turn_cap_step"  # turns of one step
TURN_CAP_MAX_KEY = "turn_cap_max"  # no cap is above this, whatever its base and the change
TURN_WARN_SHARE = 0.75  # share of the cap at which the session is told to write its report
TURN_WARN_EVENTS = ("PostToolUse", "PostToolUseFailure")  # the hook events that carry the warning: after each tool call, also a failed one

__project_defaults__: dict = {
    REVIEWER_TURNS_KEY: 40,  # the base of the auditors: 2 of 2362 reviews took more
    TURN_CAP_LINES_KEY: 1000,
    TURN_CAP_STEP_KEY: 5,
    TURN_CAP_MAX_KEY: 100,
}
