"""Early plan settings: the record file an early plan leaves in its stage folder,
its status words, and the Plan.md row fields its digest covers (early_plan_state)."""

EARLY_PLAN_FILE = "early-plan.json"  # the early plan state record, inside the stage folder it plans beside
EARLY_PLAN_PLANNING = "planning"  # status: the early planner is still writing the next phase
EARLY_PLAN_PLANNED = "planned"  # status: the early plan finished and waits for its acceptance check
EARLY_PLAN_FAILED = "failed"  # status: the early plan failed, or its record cannot be read
EARLY_PLAN_STATUSES = frozenset({EARLY_PLAN_PLANNING, EARLY_PLAN_PLANNED, EARLY_PLAN_FAILED})
# the Plan.md row fields the record digest covers; status and tasks are left out, so a status change does not stale a plan
EARLY_PLAN_ROW_FIELDS = ("goal", "done_when", "depends", "paths")
EARLY_PLAN_RECORD_KEYS = ("planned_from", "digest", "status", "planner_pid")  # the keys of one record object, in file order
