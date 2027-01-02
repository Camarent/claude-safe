"""Settings of the plan tool and of a planning run: the rules it prints with an example, the planner's pack, the size advice, and the soft limits of a plan."""

# what a refusal of the plan tool adds: the rule in one line and an accepted form (plan_refusal.told)
REFUSAL_RULES = {
    "unknown-depends": "a dependency names a task or manual step that exists; entries of one `cs-plan batch` may name each other in any order. Example: "
    "--depends task-2,ops-1",
    "cycle": "no task may wait for itself through others: first remove the edge that points the other way. Example: cs-plan edit-task --id 6 --drop-depends 13",
    "ambiguous-name": "a file name that several tracked files share is written with its path once in --paths, --also, --done or --test. Example: "
    "src/core/store.py",
    "no-file": "a task names each file it edits. Example: --paths src/a.py, or `src/a.py` in --done",
    "no-stage": 'a stage is created first. Example: cs-plan stage-init --stage NAME --goal "TEXT"',
    "no-plan": "only a plan with phases has an acceptance checklist; a one-stage plan needs none, so leave it out. A big plan starts with: cs-plan "
    'plan-init --feature NAME --goal "TEXT"',
    "unknown-field": "a field goes by its name or by its label in the task file. Example: --field done --value TEXT, or --field Done --value TEXT",
    "entry": "an entry is a JSON object with the long options of `cs-plan task` as keys, without before, stage and dir. Example: "
    '{"title": "T", "paths": "src/a.py", "test": "CMD", "done": ["first result", "second result"], "depends": "task-1"}',
    "arguments": "one value per option, quoted for the shell; text with quotes, backticks or `$` goes into a file: cs-plan batch --stage NAME --file "
    "tasks.json",
}

# what `cs-plan check` adds once per error kind, and the planner's pack lists: the rule in one line and an accepted form
KIND_RULES = {
    "sessioncmd": "a command on a Test line, or in backticks on a Done line, is one a dev session may run: one test command, no shell string and no "
    "variable before it. Several commands are several Test lines",
    "done-missing": "a path on a Done or Test line exists in the repo, or is a Predicted path of this task or of one it depends on. Example: name the new "
    "file in --paths of the task that makes it",
    "quote-missing": "a message quoted on a Done line exists in a tracked file, or the line says that the task adds it. Example: Done: the task adds the "
    'message "no free slot"',
    "ignored-done": "a path on a Done, Goal or Test line is tracked by git, never a git-ignored or work-folder one",
    "docs-link": "a task that removes a file also removes the links to it in the docs: add the docs file to its paths",
    "docs-wave": "a docs task depends on the code task it describes and names that code file. Example: --depends task-2 --inputs src/a.py",
    "test-run": "a new test file is run by a Test line of the task that makes it",
    "delete-split": "a file goes in one task together with the tests and docs that name it",
    "needless-edge": "a dependency has a reason in the text: a shared source file, or a file or symbol of the earlier task. Example: --inputs src/a.py",
    "input-order": "a task depends on the task that writes a file of its Inputs line",
    "research": "a research task has one tracked Outputs file, no other Predicted path and no Test line, and a later task depends on it and names that "
    "file on Inputs",
    "e2e": "a stage with the ui flag has one task whose Done names an end-to-end flow against a server or in a browser. Example: --covers e2e",
    "docs-count": "a hand-written doc holds no counts and no line numbers: describe the behaviour, name the symbol",
    "full-gate": "a done_when, checklist or Test line runs narrow tests, never the full project check: the pipeline runs that itself",
    "shell-syntax": "a command parses with `bash -n`",
    "subprocess-env": "a task that adds a test with a subprocess names the guard test the message gives in its Done",
    "orphan-task": "each task file has its row: a batch entry with the title of the file, or its id, gives it one again",
    "outputs": "an Outputs or Predicted path is a tracked file, not one in the work folder",
}
RULES_HEAD = "RULES (one line per kind of error above, with an accepted form):"  # above the rules `cs-plan check` prints

BATCH_AGAIN = (  # below the errors a batch leaves
    "To repair: correct the file and send the whole batch again, or use edit-task. An entry with the title of a task that has not started replaces that task."
)

# commands shown to the planner as Test lines; each is printed as accepted or as refused by what the session check says about it (plan_allowed.test_forms)
TEST_FORM_EXAMPLES = (
    "pytest tests/test_x.py",
    "python3 -m unittest tests/test_x.py",
    "node --test tests/x.test.js",
    "npm test -- tests/x.test.js",
    "cargo test name_of_test",
    "go test ./pkg/x",
    "make test",
    "bash -c 'setup && pytest tests/test_x.py'",
    "env NAME=value pytest tests/test_x.py",
    "python3 tests/check_x.py",
)

# the planner's pack
PLAN_PACK_FILE = "plan-pack.md"  # in the feature folder: what a script knows before the planner starts
PLAN_PACK_MAX_CHARS = 40000  # characters of the pack; the Read tool of a session takes 25,000 tokens at once
PLAN_PACK_LOOKUP_S = 120  # seconds all code lookups of one pack may take together
PLAN_PACK_FILES_MAX = 12  # files the request names whose outline is shown
PLAN_PACK_SYMBOLS_MAX = 12  # names in backticks of the request that are looked up
PLAN_PACK_SLICE_LINES = 12  # lines shown on each side of a `file:line` the request cites
PLAN_PACK_NOTE = (  # the sentence of the brief that goes with the pack
    "Read .work/{feature}/{file} first, in one call. A script built it for this plan: the limits, the forms of the plan commands, the rules behind each "
    "check error, the project's own commands and the code the request names. It is complete for the rules: reading the source of the pipeline is not needed "
    "and tells you nothing more.\n"
)

# size advice before the plan; the numbers come from stored plans and first tries (docs/modules/settings-internal.md)
TASKS_PER_ENTRY = 2.4  # planned tasks per backlog entry (median of 9 batches)
TASKS_PER_NAMED_FILE = 1.5  # planned tasks per file a request without entries names (median of 215 features, wide spread)
SIZE_MIN_ENTRIES = 2  # from this many entries on the entries give the estimate, else the files the request names
TASK_FILES_HINT = 3  # a task with more predicted files succeeds less often on its first try: advice only
TASK_LINES_HINT = 150  # the same for the lines it changes

# limits of a plan that advise and never refuse it
PLAN_OVER_EVENT = "plan-over-limit"  # metrics.jsonl event of a planning run whose plan is over a shape limit: the kept findings
SHAPE_KINDS = ("phase-size", "task-limit", "task-files", "phase-shape")  # the kinds of such findings (plan_problem.KIND_LEVELS has them as advisory)

# the strong model decides, the planner's own model writes the plan
DECISION_MAX_LINES = 60  # most lines asked of a decision record
DECISION_ASK = (
    "You are asked for DECISIONS only. The planner stopped at design questions it may not settle: answer them, a cheaper session then writes the whole "
    "plan from "
    "your record.\n"
    "{facts}"
    "Write {path} (at most {lines} lines) with the Write tool: one numbered item per question, each with the decision, the reason in one line, the "
    "contract, format or "
    "order it fixes (names, fields, states), what must not change, and how a test proves it. Add the phase cut when the design forces one, and what is "
    "left out. "
    "Decide every open point; where two ways are equal take the smaller one.\n"
    "Read only the code a decision depends on, and leave the parts of the request with no open question alone.\n"
    "Run no `cs-plan` command and write no Plan.md, TASKS.md or task file.\n"
)
DECISION_FACTS = "Its handoff is .work/{feature}/{handoff}: trust its facts and do not repeat its exploration.\n"
DECISION_NO_FACTS = "No planner ran before you: the questions are the design decisions the request needs.\n"
DECISION_REASON = "Its report: {reason}\n"
DECISION_DRAFT = "It left a draft plan; name only what has to change in it.\n"
DECISION_WRITE = (
    "The design questions of this request are settled in .work/{feature}/{file}: read it first and plan by it. Do not reopen a decision and do not "
    "ESCALATE; a point it "
    "leaves open is yours: take the smaller way and name it in the task. {facts}{draft}\n"
)
DECISION_WRITE_FACTS = "The facts found so far are in .work/{feature}/{handoff}: do not repeat that exploration. "
DECISION_WRITE_DRAFT = "A draft plan is there: amend it, do not start again. "
DECISION_HEAD = "## Design decisions\n"  # above a record taken from the report of a session that wrote no file
