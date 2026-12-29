"""Chain-advice settings of plan_check (plan_chain_advice): what a small task is in a depends chain."""

CHAIN_SMALL_FILES = (
    2  # a task with at most this many Predicted paths is small: a straight depends chain of small tasks that share a code file is named as one mergeable task
)
