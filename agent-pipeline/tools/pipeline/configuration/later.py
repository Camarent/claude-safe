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
LATER_READERS = (
    "cat",
    "diff",
    "find",
    "grep",
    "head",
    "lp",
    "ls",
    "mypy",
    "rg",
    "ruff",
    "sed",
    "stat",
    "tail",
    "wc",
)  # commands whose arguments may name a later.md tool: cmd_guard reads the names as data (`sed` and `find` only without their run forms: LATER_FIND_RUN, sed -n print scripts)
LATER_GIT_READERS = ("add", "blame", "checkout", "commit", "diff", "grep", "log", "restore", "show", "status")  # the git subcommands read the same way
LATER_GIT_DIR_OPT = "-C"  # a git global option that takes a path before the subcommand: cmd_guard skips it and the path
LATER_GIT_FLAG_OPTS = ("--no-pager",)  # git global options with no value before the subcommand: cmd_guard skips them (`-c` is not one: it runs config values)
LATER_FIND_RUN = (
    "-exec",
    "-execdir",
    "-ok",
    "-okdir",
    "-delete",
    "-fls",
    "-fprint",
    "-fprint0",
    "-fprintf",
)  # find options that run a command per file or write a file: a find that holds one is no reader
LATER_RUN_OPTS = {
    "rg": ("--pre",),
    "mypy": ("--python-e",),
    "git grep": ("--op",),
    "ruff": ("--fix", "--unsafe-fixes", "--add-noqa", "--add-ignore"),
}  # long option prefixes that make a reader run a program or rewrite files: rg --pre COMMAND, mypy's unique abbreviations of --python-executable, git grep's abbreviations of --open-files-in-pager, ruff --fix, --add-noqa and --add-ignore
LATER_RUN_SUBS = {"ruff": ("format",)}  # subcommands that make a reader rewrite files: `ruff format` (cmd_guard denies it, `ruff check` stays a reader)
LATER_RUN_SHORT = {
    "git grep": "O",
    "ruff": "o",
}  # short option letters that make a reader run a program or write a file: git grep -O<cmd> (also inside a cluster, -nO<cmd>), ruff -o FILE
LATER_GLOB_CHARS = ("{", "*", "?", "[")  # brace expansion and glob characters: unquoted, only a LATER_GLOB_READERS command may hold them
LATER_GLOB_READERS = ("cat", "diff", "grep", "head", "ls", "stat", "tail", "wc")  # readers with no option that runs a program or writes a file
LATER_EXPANSIONS = ("$",)  # characters that make any reader call unreadable for cmd_guard, unquoted or inside double quotes
LATER_WRITE_MARKS = (">",)  # unquoted text holding one of these is an output redirect (`> file`, `2>file`, `&>file`): a reader that writes a file is no reader
LATER_WRITE_OPTS = (
    "--output",
    "--output-file",
    "--junit-xml",
)  # long options that name an output file (git diff --output=FILE, ruff --output-file FILE, mypy --junit-xml FILE): cmd_guard denies them on a reader
LATER_SCRIPT = "later.py"  # the tool file of cs-later
LATER_LOOP_SCRIPT = "later_loop.py"  # the tool file of the unattended later.md loop
LATER_WRAPPER = next((n for n in cs_names() if n.endswith("later")), "cs-later")  # the wrapper name of later.py, resolved like SERVE_WRAPPER
