"""Named settings of `cs-backlog` (tools/cs_backlog.py): the backlog.md entry kinds, field labels, size limits, the lock wait, the agent subcommands and the tool names."""

import os

from .paths import PRACTICES_DIR, cs_names

BACKLOG_KINDS = ("bug", "change", "lesson", "nit", "docs")  # the kinds a backlog.md entry may carry; `cs-backlog add` refuses any other
BACKLOG_NIT_KIND = "nit"  # the kind of a backlog entry filed from a leftover review nit (nits_store.file_feature_nits)
BACKLOG_NIT_DONE = "{file}: {fix}"  # the done text of a filed nit entry: the file of the finding and the result its text asks for
BACKLOG_NOTES_PROBLEM = "Small review notes of {feature} that no task took"  # the problem text of the one entry that holds a feature's notes
BACKLOG_NOTES_DONE = "Each note of the detail is fixed, or dropped with its reason in the commit message"  # its done text; its detail lists them
BACKLOG_NIT_PROBLEM = "{file}: {text}"  # the problem text of a filed nit entry
BACKLOG_NIT_FIX_RE = r"(?is)\bfix:\s*(\S.*)"  # the part of a finding's text that names the wanted result (agents/reviewer.md asks for it)
BACKLOG_FEATURE_KIND = "feature"  # the kind of a queued feature: a big job with its own brief, run alone; not one of BACKLOG_KINDS
BACKLOG_PROBLEM_MAX = 200  # most characters of an entry's problem text
BACKLOG_DONE_MAX = 200  # most characters of an entry's done text
BACKLOG_DETAIL_MAX = 1000  # most characters of an entry's detail text
BACKLOG_ENTRY_GUIDE = os.path.join(PRACTICES_DIR, "backlog-entry.md")  # how to write an entry; `cs-backlog add --help` and the retro prompt name it
BACKLOG_FIELD_SEP = " | "  # the text between two fields of one rendered entry line
BACKLOG_FIELD_DONE = "done"  # the label of the done field in a rendered entry
BACKLOG_FIELD_SRC = "src"  # the label of the source field (where the entry was filed from)
BACKLOG_FIELD_DETAIL = "detail"  # the label of the field that holds the evidence of an entry filed with --pipeline, which has no source
BACKLOG_FIELD_FROM = "from"  # the label of the field that names the filing agent or task
BACKLOG_FIELD_COST = "cost"  # the label of the field that sums what the problem of an entry has cost so far
BACKLOG_FIELD_BLOCKED = "blocked"  # the label of the field that marks an entry held back from a batch
BACKLOG_NEXT_ID_MARK = "next-id"  # the marker line that holds the next free entry id
BACKLOG_LOCK_WAIT_S = 10.0  # seconds a writer waits for the backlog.md lock before it gives up
ENV_BACKLOG_BATCH = "CS_BACKLOG_BATCH"  # env var that overrides the batch folder name (BACKLOG_BATCH)
BACKLOG_SEEN_MAX_USD = 100.0  # most USD one `cs-backlog seen` call may add
BACKLOG_SEEN_MAX_MIN = 1440  # most minutes one `cs-backlog seen` call may add: a day
BACKLOG_COST_MIN_USD = 5.0  # an entry whose cost weighs less keeps its place by date: a small nit never passes a feature
BACKLOG_OTHER_ORIGIN = "another-project"  # the origin of an entry a project files with --pipeline: that backlog may be public, so it names no project
BACKLOG_OTHER_LOOP = "loop"  # the batch part of that origin when a loop session filed the entry; the batch name stays in its project
ENV_PIPELINE_PROJECT = "CS_PIPELINE_PROJECT"  # env var that names the checkout the pipeline is built in; it wins over PIPELINE_PROJECT_FILE
PIPELINE_PROJECT_FILE = ".pipeline-project"  # the file in the pipeline home where the config sync leaves the path of that checkout
BACKLOG_BATCH = "backlog-batch"  # the batch folder name when neither the flag nor the env var names one
BACKLOG_AGENT_SUBCOMMANDS = ("add", "list", "seen")  # the only cs-backlog subcommands an agent may run (cmd_guard denies the rest)
BACKLOG_READERS = (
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
)  # commands whose arguments may name a backlog.md tool: cmd_guard reads the names as data (`sed` and `find` only without their run forms: BACKLOG_FIND_RUN, sed -n print scripts)
# commands that check or format the python files they name and run none of them: program -> the subcommands that do so, () = the program has none. Only the
# rules on the loop and on servectl read this; cs-backlog's own rule keeps BACKLOG_READERS.
# Each has the list of the options it may have: none that loads a module (`lizard -E`), writes another file (`-o`) or names a folder.
SOURCE_TOOLS = {
    "lizard": (
        (),
        ("-l", "--languages", "-C", "--CCN", "-L", "--length", "-a", "--arguments", "-T", "--Threshold", "-w", "--warnings_only", "-m", "--modified"),
    ),
    "ruff": (
        ("check", "format"),
        (
            "--check",
            "--diff",
            "--fix",
            "--unsafe-fixes",
            "--select",
            "--extend-select",
            "--ignore",
            "--line-length",
            "--output-format",
            "--statistics",
            "--no-cache",
            "--preview",
            "-q",
            "--quiet",
        ),
    ),
    "scripts/dev.sh": (("ccn", "fix", "fmt"), ()),
}
SOURCE_SCRIPTS = ("pipeline/affected.py",)  # our scripts, by their path in the tools folder, that read the python files they name
SOURCE_RUNNERS = {"uv": ("run", ("--frozen", "--no-sync", "--locked", "-q", "--quiet"))}  # runner -> its subcommand and the options that change no program
BACKLOG_GIT_READERS = ("add", "blame", "checkout", "commit", "diff", "grep", "log", "restore", "show", "status")  # the git subcommands read the same way
GIT_PLAIN_READS = {  # the git subcommands that only read -> the options one call may have, () = any: what may follow a test run (cmd_guard_run)
    **dict.fromkeys(("blame", "diff", "grep", "log", "ls-files", "rev-parse", "show", "status"), ()),
    "branch": ("--list", "--show-current"),  # at least one of them, and no other option: every other form makes, moves or deletes a branch
}
BACKLOG_GIT_DIR_OPT = "-C"  # a git global option that takes a path before the subcommand: cmd_guard skips it and the path
BACKLOG_GIT_FLAG_OPTS = ("--no-pager",)  # git global options with no value before the subcommand: cmd_guard skips them (`-c` is not one: it runs config values)
BACKLOG_FIND_RUN = (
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
BACKLOG_RUN_OPTS = {
    "rg": ("--pre", "--hostname-bin"),
    "mypy": ("--python-e",),
    "git grep": ("--op",),
    "ruff": ("--fix", "--unsafe-fixes", "--add-noqa", "--add-ignore"),
}  # long option prefixes that make a reader run a program or rewrite files: rg --pre COMMAND and --hostname-bin COMMAND, mypy's unique abbreviations of --python-executable, git grep's abbreviations of --open-files-in-pager, ruff --fix, --add-noqa and --add-ignore
BACKLOG_RUN_SUBS = {"ruff": ("format",)}  # subcommands that make a reader rewrite files: `ruff format` (cmd_guard denies it, `ruff check` stays a reader)
BACKLOG_RUN_SHORT = {
    "git grep": "O",
    "ruff": "o",
}  # short option letters that make a reader run a program or write a file: git grep -O<cmd> (also inside a cluster, -nO<cmd>), ruff -o FILE
BACKLOG_GLOB_CHARS = ("{", "*", "?", "[")  # brace expansion and glob characters: unquoted, only a BACKLOG_GLOB_READERS command may hold them
BACKLOG_GLOB_READERS = ("cat", "diff", "grep", "head", "ls", "stat", "tail", "wc")  # readers with no option that runs a program or writes a file
BACKLOG_EXPANSIONS = ("$",)  # characters that make any reader call unreadable for cmd_guard, unquoted or inside double quotes
BACKLOG_WRITE_MARKS = (
    ">",
)  # unquoted text holding one of these is an output redirect (`> file`, `2>file`, `&>file`): a reader that writes a file is no reader
BACKLOG_WRITE_OPTS = (
    "--output",
    "--output-file",
    "--junit-xml",
)  # long options that name an output file (git diff --output=FILE, ruff --output-file FILE, mypy --junit-xml FILE): cmd_guard denies them on a reader
BACKLOG_SHELL_RUNNERS = (
    "sh",
    "bash",
    "zsh",
    "dash",
    "ksh",
    "fish",
    "xargs",
    "parallel",
)  # command words that run text read from their input (`grep ... | sh`, `git log | xargs`): with one in a command, a reader's output is code, so no segment counts as data (cmd_guard_rules._runs_shell)
# interpreters (versions cut off: `python3.12` is python) that run their input as code when the call names no script, with the short option letters that
# give the code or module instead (then the input is data)
BACKLOG_STDIN_INTERPRETERS = {
    "python": "cm",
    "perl": "eE",
    "ruby": "e",
    "node": "ep",
}
BACKLOG_INTERPRETER_VALUE_OPTS = {
    "python": ("-X", "-W"),
    "perl": ("-I", "-M", "-m"),
    "ruby": ("-I", "-r"),
    "node": ("-r", "--require", "--import", "--loader", "-C", "--conditions"),
}  # interpreter options with a value, in the word or the next one: it is no script operand and gives no code
BACKLOG_INTERPRETER_CODE_OPTS = ("--eval", "--print")  # long options that give the code
BACKLOG_STDIN_WORDS = ("-", "/dev/stdin")  # script operands that mean "read the code from the input"
BACKLOG_PYTHON_WORDS = ("python", "pypy")  # interpreter names, versions cut off, whose text cmd_guard_queue reads as python
# option clusters that edit a file in place, per editor: `sed -Ei.bak`, `perl -pi`; the other awk names take `-i inplace`
QUEUE_IN_PLACE_CLUSTERS = {"sed": r"-[nErsuz]*i", "perl": r"-[acnplswtTuUWX0-9]*i", "ruby": r"-[aclnpswW0-9]*i"}
QUEUE_LAST_OPERAND_WRITERS = ("cp", "install", "ln", "rsync")  # commands that write their last operand: a queue file named first is only read
QUEUE_WRITERS = (
    *("dd", "ed", "ex", "mv", "patch", "rm", "shred", "sponge", "tee", "truncate", "unlink", "vi", "vim"),
)  # commands that change or remove a queue file they name
QUEUE_GIT_WRITERS = ("checkout", "restore", "rm", "mv", "clean")  # git subcommands that change the working copy of a file they name
QUEUE_OUTPUT_OPTIONS = ("--output-document", "--output-file", "--output", "-o", "-O")  # options whose value is a file the command writes (sort, curl, wget)
QUEUE_OUTPUT_OPTION_READERS = ("grep", "egrep", "fgrep", "rg", "cs-backlog", "echo", "printf")  # commands whose -o or -O names no output file, or is text
QUEUE_COMMAND_OPENERS = ("do", "then", "else", "elif", "if", "while", "until", "!", "{", "in")  # shell words a command follows
QUEUE_RUN_WRAPPERS = (
    *("sudo", "doas", "command", "builtin", "exec", "xargs", "parallel", "stdbuf", "setsid", "nice", "ionice", "nohup", "snip", "cs-qrun", "busybox"),
)  # commands that run the command among their words
QUEUE_CODE_FLAGS = {
    "python": r"-\w*c$",
    "node": r"-\w*[ep]$|--eval$|--print$",
    "perl": r"-\w*[eE]$",
    "ruby": r"-\w*e$",
}  # the option of an interpreter whose next word is its program text
QUEUE_CODE_WRITE = (
    r"(?i)write_?file|append_?file|write_?stream|copy_?file|\bunlink|\brename|\btruncate|\brm(?:Sync)?\(|\.(?:write|delete|rm|mv|cp)\b"
    r"|open\b[^;\n]*[\"'][rbt]*[wax+]|open\b[^;\n]*[\"']\+?>"
)  # a call in node, perl or ruby text that writes, moves or removes a file
BACKLOG_SCRIPT = "cs_backlog.py"  # the tool file of cs-backlog
BACKLOG_LOOP_SCRIPT = "cs_backlog_loop.py"  # the tool file of the unattended backlog.md loop
BACKLOG_LOOP_FORWARDER = "backlog_loop.py"  # the old name of the loop tool file: it only forwards, for a timer unit installed before the rename
BACKLOG_OLD_SCRIPT = "backlog.py"  # the name of the cs-backlog tool file in a checkout from before the rename
BACKLOG_TOOL_NEIGHBOUR = (
    "pipeline/backlog_wake.py"  # lies beside our queue tools in every checkout, old or new: a file with an old name and without it is another project's
)
BACKLOG_WRAPPER = next((n for n in cs_names() if n.endswith("backlog")), "cs-backlog")  # the wrapper name of cs_backlog.py, resolved like SERVE_WRAPPER
BACKLOG_LOOP_WRAPPER = next(
    (n for n in cs_names() if n.endswith("backlog-loop")), "cs-backlog-loop"
)  # the wrapper name of cs_backlog_loop.py, resolved like BACKLOG_WRAPPER
BACKLOG_PLAN_SCRIPT = "plan.py"  # the tool file of cs-plan
BACKLOG_PLAN_SCRIPT_DIR = "tools"  # the folder name a plan script must sit in for cmd_guard to read its call as cs-plan
BACKLOG_PLAN_PYTHON = "python3"  # the interpreter word of a direct plan script call (`python3 -I .../tools/plan.py SUB`)
BACKLOG_PLAN_PYTHON_ISOLATED = "-I"  # the isolated-mode flag word of a direct plan script call (`python3 -I .../tools/plan.py SUB`)
BACKLOG_PYTHON_WORD = "python3"  # the interpreter word of a `python3 -c TEXT` call that the queue store names are read in (cmd_guard_rules._python_store_call)
BACKLOG_PYTHON_TEXT_FLAG = "-c"  # interpreter flag: run the next word as python text (cmd_guard_rules._python_store_call)
BACKLOG_PYTHON_MODULE_FLAG = "-m"  # interpreter flag: run a module, named by the next word or attached (cmd_guard_rules._python_store_call)
BACKLOG_STORE_NAMES = ("backlog_store", "BacklogStore")  # the queue store factory and class: an agent's python -c text may not name them
BACKLOG_PLAN_TEXT_SUBS = (
    "stage-init",
    "plan-init",
    "phase",
    "task",
    "edit-task",
    "acceptance",
    "batch",
)  # cs-plan subcommands that only write plan text: their arguments are data for cmd_guard. `check` and `run` execute, so they stay judged as commands
