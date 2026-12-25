"""Named settings of `cs-later` (tools/later.py): the later.md entry kinds, field labels, size limits, the lock wait, the agent subcommands and the tool names."""

from .paths import cs_names

LATER_KINDS = ("bug", "change", "lesson", "nit", "docs")  # the kinds a later.md entry may carry; `cs-later add` refuses any other
LATER_PROBLEM_MAX = 200  # most characters of an entry's problem text
LATER_DONE_MAX = 200  # most characters of an entry's done text
LATER_FIELD_SEP = " | "  # the text between two fields of one rendered entry line
LATER_FIELD_DONE = "done"  # the label of the done field in a rendered entry
LATER_FIELD_SRC = "src"  # the label of the source field (where the entry was filed from)
LATER_FIELD_FROM = "from"  # the label of the field that names the filing agent or task
LATER_FIELD_BLOCKED = "blocked"  # the label of the field that marks an entry held back from a batch
LATER_NEXT_ID_MARK = "next-id"  # the marker line that holds the next free entry id
LATER_LOCK_WAIT_S = 10.0  # seconds a writer waits for the later.md lock before it gives up
LATER_DETAIL_DIR = "later-detail"  # the folder under .notes that holds the long text of an entry
LATER_ID_PREFIX = "L"  # the letter that opens every entry id (L12)
LATER_DETAIL_SUFFIX = ".md"  # the extension of a detail file, named by the id of its entry
ENV_LATER_BATCH = "CS_LATER_BATCH"  # env var that overrides the batch folder name (LATER_BATCH)
LATER_BATCH = "later-batch"  # the batch folder name when neither the flag nor the env var names one
LATER_AGENT_SUBCOMMANDS = ("add", "list")  # the only cs-later subcommands an agent may run (cmd_guard denies the rest)
LATER_READERS = ("cat", "grep", "head", "lp", "ls", "tail", "wc")  # commands whose arguments may name a later.md tool: cmd_guard reads the names as data
LATER_GIT_READERS = ("add", "blame", "diff", "log", "show", "status")  # the git subcommands read the same way
LATER_SCRIPT = "later.py"  # the tool file of cs-later
LATER_LOOP_SCRIPT = "later_loop.py"  # the tool file of the unattended later.md loop
LATER_WRAPPER = next((n for n in cs_names() if n.endswith("later")), "cs-later")  # the wrapper name of later.py, resolved like SERVE_WRAPPER
