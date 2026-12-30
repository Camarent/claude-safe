"""Named settings of the chain of the backlog.md loop (tools/cs_backlog_loop.py main): the self-filed limit that stops a run of batches
made only of entries the loop filed itself, and the skip texts of a held wake."""

BACKLOG_LOOP_SELF_FILED_LIMIT_KEY = "self_filed_limit"  # the backlog_loop setting: the self-fed count at which only self-filed entries wait
BACKLOG_LOOP_SELF_FILED_LIMIT = 2  # the self_filed_limit value when the backlog_loop setting does not set it
BACKLOG_SELF_FILED_SKIP = (  # the skip reason of a wake held by the limit
    "the self-filed limit {limit} is reached: only entries the loop filed itself are open, so no batch starts until an entry from a person is open"
)
BACKLOG_UNFINISHED_SKIP = (  # the skip reason of a wake held by the unmerged work of the batch before it
    "batch {batch} gave up with unmerged work on branch {branch}: merge that branch or delete it, then the loop starts the next batch"
)
