"""Constants of the blocked message: the one message a final block sends, and the key of its digest in the run-notice state file."""

BLOCKED_NOTICE_KEY = "blocked"  # the key in the run-notice state file of the time (epoch seconds) the owner last got a question of the run
BLOCKED_NOTICE_TITLE = "Pipeline blocked"  # the first line of the blocked message
BLOCKED_NOTICE_BLOCK_LABEL = "Block: "  # the label before the first line of the BLOCKED.md of the stop
ROOT_CAUSE_LABEL = "Root cause after the fixer: "  # the label before what became of the root cause: fixed, or the task the fixer filed
BLOCKED_NOTICE_DECISION_LABEL = "Decision needed: "  # the label before the question only the owner can answer
BLOCKED_NOTICE_NO_DECISION = "read {report}, it has no decision line"  # the question of a needs-owner fix report that lacks its decision line
BLOCKED_NOTICE_UNREADABLE = "the fix reports of {folder} cannot be read; look at the block there"  # the question of a block whose reports or log are damaged
BLOCKED_NOTICE_TOOLING = "Blocked: tooling or environment, for the lead session. No decision needed yet."  # a block with no question for the owner
BACKLOG_OPEN_NOTE = "open batch: notice sent"  # the note of a landed batch whose failed sync already sent its one open notice: later failed wakes send nothing
BACKLOG_OPEN_RESULT = "open"  # the result word of the title of the open-batch notice
BACKLOG_OPEN_REASON_LABEL = "Reason: "  # the label before the plain reason the sync of a landed batch failed
BACKLOG_OPEN_RETRY = "No decision needed: the loop retries the sync on each wake."  # the last line of the open-batch notice
