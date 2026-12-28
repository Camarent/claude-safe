"""Named settings of the chain of the backlog.md loop (tools/backlog_loop.py main): the self-filed limit that stops a run of batches
made only of entries the loop filed itself, and the skip text that names it."""

BACKLOG_LOOP_SELF_FILED_LIMIT_KEY = "self_filed_limit"  # the backlog_loop setting: the self-fed count at which only self-filed entries wait
BACKLOG_LOOP_SELF_FILED_LIMIT = 2  # the self_filed_limit value when the backlog_loop setting does not set it
BACKLOG_SELF_FILED_SKIP = (  # the skip reason of a wake held by the limit
    "the self-filed limit {limit} is reached: only entries the loop filed itself are open, so no batch starts until an entry from a person is open"
)
