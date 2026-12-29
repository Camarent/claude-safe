"""Early plan settings: the record file an early plan leaves in its stage folder,
its status words, and the Plan.md row fields its digest covers (early_plan_state)."""

EARLY_PLAN_FILE = "early-plan.json"  # the early plan state record, inside the stage folder it plans beside
EARLY_PLAN_LOG = "early-plan.log"  # the output log of one early planner child, in the phase folder it plans (appended, never the driver's pipe)
EARLY_PLAN_PLANNING = "planning"  # status: the early planner is still writing the next phase
EARLY_PLAN_PLANNED = "planned"  # status: the early plan finished and waits for its acceptance check
EARLY_PLAN_FAILED = "failed"  # status: the early plan failed, or its record cannot be read
EARLY_PLAN_STATUSES = frozenset({EARLY_PLAN_PLANNING, EARLY_PLAN_PLANNED, EARLY_PLAN_FAILED})
# the Plan.md row fields the record digest covers; status and tasks are left out, so a status change does not stale a plan
EARLY_PLAN_ROW_FIELDS = ("goal", "done_when", "depends", "paths")
EARLY_PLAN_RECORD_KEYS = ("planned_from", "digest", "status", "planner_pid")  # the keys of one record object, in file order
EARLY_PLAN_TREE_TMP_PREFIX = "early-plan-tree-"  # early_plan_tree.py: prefix of the temp dir one code tree lives in (removed on exit)
EARLY_PLAN_TREE_DIR = "tree"  # early_plan_tree.py: the folder name of the tree when the repo is the workspace itself
EARLY_PLAN_EVENT = "early-plan"  # early_plan_child.py: the metrics event name of one early plan child run
EARLY_PLAN_SUBCOMMAND = "plan-early"  # early_plan_child.py: the wave subcommand that runs the early plan child
EARLY_PLAN_SETTING = "early_plan"  # project setting: plan the next phase when the current phase has every task merged (off by default)
EARLY_PLAN_ENTRY = "wave.py"  # the wave entry script under TOOLS: the planner child runs `plan-early` through it
EARLY_PLAN_POLL_S = 5.0  # early_plan_recheck.py: seconds between two looks at a live early planner at phase start

__project_defaults__: dict = {EARLY_PLAN_SETTING: False}  # gathered into PROJECT_DEFAULTS (defaults.py)
