"""Settings of the batched examiner: the pack of an entry, the sessions that hold several entries, and the triage facts recorded beside each result."""

EXAM_SIDE_PREFIX = "exam-"  # step id prefix of the steps beside the looks (pack, sessions, rerun of the scripts): their DONE says nothing about an entry
EXAM_PACK_STEP = "exam-pack"  # step id of the script step that writes the packs
EXAM_SESSION_STEP = "exam-s{n}{suffix}"  # step id of the n-th examiner session; its suffix is that of the looks it holds (`exam-s1`, `exam-s1-2`)
EXAM_LOOKS_KEY = "exam_looks"  # dispatch event field of a session: {look step id: the earlier findings that look must answer}
EXAM_ENTRY_FIELD = "entry"  # field of the report input of a session: the entry the report is about
EXAM_BLOCK_FILE = "exam-block-{rid}-{look}.md"  # in the reports folder: the report of one look, written by session RID

# the packs
EXAM_PACK_FILE = "exam-pack-{entry}.md"  # in the audits folder: what a script knows about the entry, for its first look
EXAM_PACKS_FILE = "exam-packs.json"  # beside them: {"entries": {entry: {"head": commit, "chars", "files", "functions", "triage"}}}
EXAM_PART_FILE = "exam-part-{look}.md"  # beside them: the brief part of a look without a pack, when its session holds several looks
EXAM_PACK_MAX_CHARS = 45000  # characters of one pack; the Read tool of a session takes 25,000 tokens at once (CHARS_PER_TOKEN)
EXAM_LEFT_OUT_NAMES = 40  # parts a capped pack names of those it leaves out
PATCHES_DIR = "patches"  # folder of a stage's work folder: one patch per merged task, `task-2.patch`, and `task-2__<repo>.patch` for a nested repo
EXAM_LOOKUP_S = 900  # seconds all code lookups of one pack step may take together, shared evenly by the entries still to come
EXAM_LOOKUP_ENTRY_S = 120  # and the most one entry takes of them; its pack then goes on without functions and callers
EXAM_FUNCTION_MAX_LINES = 80  # a longer changed function is shown in windows around its changed lines
EXAM_FUNCTION_WINDOW = 12  # lines of such a window on each side of a changed line
EXAM_CALLERS_MAX = 4  # callers shown of one changed function
EXAM_CALLER_CONTEXT = 1  # lines shown on each side of a call
EXAM_WIDE_CONTEXT = 25  # lines of context of a diff hunk in a file the code index knows nothing about
EXAM_SHARED_LINE_MIN = 4  # letters and digits of a changed line that can say which task a hunk of the stage comes from: a lone bracket says nothing
EXAM_MUTATION_PATTERN = r"mutat|mutant"  # a line of a dev or reviewer report about a mutation check
EXAM_MUTATION_LINE_MAX = 600  # characters kept of such a line

# the sessions; where the token numbers come from: docs/modules/settings-internal.md
EXAM_BUDGET_TOKENS = 120000  # the context a session is expected to end with: looks are added while it stays under this
EXAM_START_TOKENS = 13000  # context of an examiner session before its first answer
EXAM_READING_TOKENS = 30000  # context one look adds beside its pack: 18,000 for its answers and runs (measured), the rest for code it still opens (assumed)
CHARS_PER_TOKEN = 2.2  # characters of a tool result per token of context (measured)
EXAM_ALONE_AFTER = 2  # a look that this many sessions left without a report gets a session of its own
EXAM_LOOK_TURNS = 40  # turns the cap of a session grows by for each look after its first

# what a clean report shows, and the numbers of a session
SCENARIOS_KEY = "scenarios"  # key of an examination: what ran, each {SCENARIO_DOES, SCENARIO_RAN, SCENARIO_COVERS}
SCENARIO_DOES = "does"  # input, expected and actual result
SCENARIO_RAN = "ran"  # the command
SCENARIO_COVERS = "covers"  # the changed files or functions it went through
EXAM_COVERS_SHOWN = 12  # files and functions a refusal names
EXAM_METRICS_KEY = "exam"  # field of a session row in metrics.jsonl: {"end_context", "files_read", "looks": [{"look", "verdict", "answers", "usd"}], "missed"}

# triage, recorded only: every entry is examined in full
EXAM_TRIAGE_KEY = "exam_triage"  # report event field of a first look: the class a script would give the entry, and the facts behind it
TRIAGE_CLASS = "class"
TRIAGE_DEEP, TRIAGE_LIGHT = "deep", "light"
TRIAGE_FACTS = "facts"  # the facts that make the entry deep, by the names below
TRIAGE_SIZE, TRIAGE_CRITERIA, TRIAGE_EXCUSED, TRIAGE_UNPROVED = "size", "criteria changed", "excused behaviour", "criterion without a test"
TRIAGE_UNKNOWN = "no task found"  # a script knows nothing about the entry
TRIAGE_TASKS = "tasks"  # beside the facts: the tasks of the entry
TRIAGE_LINES = "changed_lines"  # and the lines their patches add and remove, without tests and documents
TRIAGE_OPEN = "unproved"  # and the done criteria without a test, `task-2/C3`
TRIAGE_DEEP_TASKS = 2  # from this many tasks on an entry is deep
TRIAGE_DEEP_LINES = 90  # and from this many changed lines on
TRIAGE_ENOUGH = 25  # looks after which the owner decides on a lighter examination
