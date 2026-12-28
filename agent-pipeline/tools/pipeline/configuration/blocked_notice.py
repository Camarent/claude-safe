"""Constants of the blocked message: the one message a final block sends, and the key of its digest in the run-notice state file."""

BLOCKED_NOTICE_KEY = "blocked"  # the key of the block digest in the run-notice state file: the digest of the BLOCKED.md the last message named
BLOCKED_NOTICE_TITLE = "Pipeline blocked"  # the first line of the blocked message
BLOCKED_NOTICE_BLOCK_LABEL = "Block: "  # the label before the first line of the BLOCKED.md of the stop
BLOCKED_NOTICE_CAUSE_LABEL = "Needs lead: "  # the label before the needs-lead reason of a fix report
BLOCKED_NOTICE_DECISION_LABEL = "Decision needed: "  # the label before the open asks the lead must decide
BLOCKED_NOTICE_NO_ASK = "none"  # the decision text when no ask is open
