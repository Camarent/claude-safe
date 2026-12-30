"""Constants of the blocked message: the one message a final block sends, and the key of its digest in the run-notice state file."""

BLOCKED_NOTICE_KEY = "blocked"  # the key of the block digest in the run-notice state file: the digest of the BLOCKED.md the last message named
BLOCKED_NOTICE_TITLE = "Pipeline blocked"  # the first line of the blocked message
BLOCKED_NOTICE_BLOCK_LABEL = "Block: "  # the label before the first line of the BLOCKED.md of the stop
BLOCKED_NOTICE_CAUSE_LABEL = "Needs lead: "  # the label before the needs-lead reason of a fix report
BLOCKED_NOTICE_DECISION_LABEL = "Decision needed: "  # the label before the open asks the lead must decide
BLOCKED_NOTICE_LEAD_CAUSES = (
    "pipeline",
    "environment",
    "flaky",
)  # the fix-report causes the lead session clears by itself: such a block sends the person no message
BLOCKED_NOTICE_LEAD_LINE = "blocked: for the lead session, no message to the person: {asks}. The stuck reminder tells the person if it stays blocked."
BLOCKED_NOTICE_NO_ASK = "none"  # the decision text when no ask is open
BACKLOG_OPEN_NOTE = "open batch: notice sent"  # the note of a landed batch whose failed sync already sent its one open notice: later failed wakes send nothing
BACKLOG_OPEN_RESULT = "open"  # the result word of the title of the open-batch notice
BACKLOG_OPEN_REASON_LABEL = "Reason: "  # the label before the plain reason the sync of a landed batch failed
BACKLOG_OPEN_DECISION = "fix the failed sync; the loop retries it on each wake"  # the decision the lead must take, the text after BLOCKED_NOTICE_DECISION_LABEL
