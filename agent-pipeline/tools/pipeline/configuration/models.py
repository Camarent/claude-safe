"""Model names of `claude --model` and the agent files, and the auditor model tables: the first-pass model of an escalating auditor
and the escalation rerun (verdicts.py re-exports them)."""

MODEL_HAIKU, MODEL_SONNET, MODEL_OPUS = "haiku", "sonnet", "opus"  # model names of `claude --model` and the agent files
DEV_TOP_MODEL = MODEL_OPUS  # the last step of the dev ladder: one run after the checks stayed red on the Sonnet dev's work, before the stop
WEBTEST_MODEL = MODEL_SONNET  # model of the final browser check: multi-step flows are too much for the cheapest model
EXAMINER_MODEL = MODEL_SONNET  # model of the examiner sessions
REVIEWER_EFFORT = {MODEL_SONNET: "medium"}  # effort a reviewer dispatch passes for its model; a model not named here runs at the effort of agents/reviewer.md
AUDITOR_ESCALATE = ("sec-auditor", "arch-auditor")  # auditors that start on a cheaper model and may answer ESCALATE (unfinished areas) to get one Opus rerun
AUDITOR_START_MODEL = {
    "sec-auditor": MODEL_SONNET,
    "arch-auditor": MODEL_SONNET,
}  # first-pass model of an escalating auditor (owner 2026-11-08: sec was Opus); effort high still means Opus
AUDITOR_ESCALATE_MODEL = MODEL_OPUS  # model of the rerun after an auditor ESCALATE
AUDIT_ESCALATE_SUFFIX = "-opus"  # step id suffix of that rerun (audit-sec-opus); its report overwrites the first pass report
