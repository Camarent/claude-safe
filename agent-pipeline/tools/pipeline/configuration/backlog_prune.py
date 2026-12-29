"""Named settings of the backlog batch folder prune (pipeline/backlog_prune.py): the loop setting for the age limit, its default,
and the length of a day."""

BACKLOG_LOOP_FOLDER_DAYS_KEY = (
    "folder_days"  # the backlog_loop setting: days a batch folder may stay untouched before the prune deletes it; 0 switches the prune off
)
BACKLOG_FOLDER_DAYS_DEFAULT = 30  # the folder_days value when the backlog_loop setting does not set it
BACKLOG_PRUNE_DAY_S = 86400  # seconds in one day, the unit of folder_days
BACKLOG_BATCH_NAME_SEP = "-"  # between BACKLOG_BATCH_PREFIX and the time stamp in a batch folder name
GIT_WORKTREE_LINE = "worktree "  # the prefix of each worktree line of git worktree list --porcelain: the folder follows it
