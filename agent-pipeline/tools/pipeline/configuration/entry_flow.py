"""Entry settings: what each step of a backlog entry's flow reads and writes (its line in the briefs, its examiner, its fix tasks), with
their project setting defaults (gathered into PROJECT_DEFAULTS through `__project_defaults__`)."""

FIX_COVER_PREFIX = "fix-cover:"  # plan check error: a fix plan neither plans nor drops a blocking finding of its round
FIX_EXTRA_PREFIX = "fix-extra:"  # plan check error: a task of a fix plan names no finding the plan was asked for
FILE_FINDINGS_STEP = "file-findings"  # step id, and ops_steps verb, of the script that files the findings of audits that open no fix round
FIX_COMMITS_MAX = 20  # most commits since the last green run that the brief of a fix plan for red checks lists
ANSWERS_HEADER = "Answers"  # task file header `Answers: audit-sec/S1, audit-arch/W1`: the findings the fix task fixes
REQUEST_REST_KEY = "request_rest_min_chars"  # from this much text beside its entry lines, a request gets one more entry for that text
REQUEST_REST_MIN_CHARS = 60  # default of REQUEST_REST_KEY: more than a sentence such as "Close these entries, one task each."
REQUEST_MARK = "<!-- written from the request by cs-plan run: {digest} -->"  # first line of an entries file made from a request with this digest
REQUEST_ENTRY_ID = "L0"  # the id of the one entry that stands for a whole request; a backlog file numbers from 1
REQUEST_ENTRY_DONE = "every statement of the request holds in the running code"  # its done sentence
REQUEST_REST_DONE = "every statement of the request outside the entries listed in it holds in the running code"  # the same when the request lists entries too
REQUEST_ENTRY_PROBLEM = "the request of feature {feature}"  # its problem text when the request has no usable first line
REQUEST_PLAN_NOTE = (  # planner brief of a feature with two or more entries
    "The request holds the entries {ids} (file {path}). Plan every entry, use its done sentence as the proof that it is finished, and put the id of each "
    "entry in the title of each task that closes it (in the goal of its phase, when you plan phases). An examiner later proves each entry by running code.\n"
)
REQUEST_PHASE_NOTE = (  # the same for the planner of one phase
    "The whole feature holds the entries {ids} (file {path}). Plan only the entries that the goal of this phase covers; the other phases plan the rest. Use "
    "the done sentence of an entry as the proof that it is finished, and put its id in the title of each task that closes it.\n"
)

EXAMINER_TURNS_KEY = "examiner_max_turns"  # `claude --max-turns` of an examiner session
EXAMINER_MAX_TURNS = 80  # default of EXAMINER_TURNS_KEY, 0 = no cap: the cap of the auditors' rerun, as it runs six or more scenarios and a cut loses its reply

ENTRY_ID_PATTERN = r"\bL\d+\b"  # an entry id in a task title or an `Entry:` header
ENTRY_HEADER = "Entry"  # task file header `Entry: L12`: the entry of a task whose title names none (a fix task)

# the entry of a task in its dev and reviewer briefs (entry_split.py); the SPLIT texts are for an entry that other tasks carry too
ENTRY_DEV_USE = (
    "Backlog entry of this task: the owner's own words, which the task file serves. Build what the entry asks for; when the task file misses or "
    "contradicts it, say so in your report (ESCALATE when it changes what you build):"
)
ENTRY_REVIEW_USE = (
    "Backlog entry of this task: judge the diff against the entry too, not only against the Done lines. A diff that meets the Done lines and leaves "
    "the entry's own case broken is a FAIL:"
)
ENTRY_SPLIT_DEV_USE = (
    "Backlog entry that this task closes together with other tasks: the owner's own words. Build all that your Done line asks for, also when a listed task "
    "names the same part: the Done line wins over the list. Leave the other parts of the tasks listed below to them, and do not break a merged one. When your "
    "Done line misses or contradicts the entry, say so in your report (ESCALATE when it changes what you build); a part that neither your Done line nor a "
    "listed task holds is such a miss:"
)
ENTRY_SPLIT_REVIEW_USE = (
    "Backlog entry that this task closes together with other tasks: it says what the Done line of this task is for. Judge that Done line on the code as it "
    "stands with this diff; it wins over the list below, also when a listed task names the same part. A diff that meets the Done line by its words and leaves "
    "this task's own part of the entry broken is a FAIL. A diff that breaks a merged part of a listed task is a FAIL too. Any other part that a listed task "
    "holds, not built yet or built by that task, is no finding: do not FAIL for it, and do not ask this dev to build it. A part of the entry that neither "
    "this task nor a listed one holds: note it in your report, without a FAIL. An examiner judges the whole entry after the last task:"
)
ENTRY_PARTS_HEAD = "The other tasks of the entry:"
ENTRY_PART_MERGED = "merged, in the base of this job"  # state of such a task in its line: its merge commit is in the history of the job branch
ENTRY_PART_ELSEWHERE = "merged into the stage, not seen in the base of this job"  # merged too, but that commit is not there or not known
ENTRY_PART_OTHER = "planned, its own dev builds it"  # any other state
ENTRY_PARTS_MAX = 30  # a brief lists at most this many of them: one entry can stand for a whole feature
ENTRY_PART_DONE_CHARS = 160  # and this much of the Done text of each: 30 of them stay under 10,000 characters
ENTRY_PARTS_LEFT_OUT = "- and {count} more of the feature"  # the line for the rest

# examiner steps and their findings
EXAMINER_STEP_PREFIX = "audit-exam-"  # step id prefix of the examiner of one entry (`audit-exam-L12`): an audit step by its prefix
EXAM_AGAIN_SUFFIX = "-2"  # step id suffix of the second look, after the fix round
EXAM_LAST_SUFFIX = "-3"  # the same of the last look, after the one extra round (exam_last.py)
EXAM_LATER_SUFFIXES = (EXAM_AGAIN_SUFFIX, EXAM_LAST_SUFFIX)  # the looks that judge a fix, not the whole entry
EXAM_MET, EXAM_PARTLY, EXAM_NOT_MET = "met", "partly met", "not met"  # the status words of an examination
EXAM_NOT_CHECKED = "not checked"  # the status when no scenario could be run
EXAM_STATUSES = (EXAM_MET, EXAM_PARTLY, EXAM_NOT_MET, EXAM_NOT_CHECKED)
UNCHECKED_KEY = "unchecked"  # key of an examination, and of its report event: the scenarios that could not be run, each with the command and its error
UNCHECKED_RAN_KEY = "unchecked_ran"  # key of a second examination: the unchecked scenarios of the first one that ran this time, copied word for word
UNEXAMINED_KEY = "unexamined"  # key of an examiner's report event: true when it could run no scenario of the entry
UNEXAMINED_REASON = "landed, but nothing of it could be checked here: {text}"  # why such an entry stays in the backlog, blocked
SKIPPED_LOOK = "not examined, the lead skipped its examiner: {note}"  # listed under UNCHECKED_KEY for an entry whose look was skipped
READ_ONLY_FAULT = "read, not run: {text}"  # how a high or medium fault of the entry that was only read is listed under UNCHECKED_KEY
UNCHECKED_LINE = "NOT CHECKED: {entry}: {text}"  # how the PR body and the end message show one of them
EXAM_BLOCKING_SEVERITIES = ("high", "medium")  # a finding of these severities blocks the entry when it was reproduced
EXAM_SEVERITIES = (*EXAM_BLOCKING_SEVERITIES, "low")
EXAM_RAN = "ran"  # the finding was reproduced by running code; anything else was only read
EXAM_READ = "read"  # the other word: the finding was only read
EXAM_KIND_CODE = "code"  # the finding is about the code
EXAM_KIND_SPEC = "spec"  # the finding is about the task text, not the code
EXAM_SCOPE_ENTRY = "entry"  # the finding is inside the entry; anything else goes to the backlog
EXAM_SCOPE_OTHER = "other"  # the finding is outside the entry
EXAM_WORDS = {  # finding fields and the words each may hold; a finding with another word is no proof
    "severity": EXAM_SEVERITIES,
    "how": (EXAM_RAN, EXAM_READ),
    "scope": (EXAM_SCOPE_ENTRY, EXAM_SCOPE_OTHER),
    "kind": (EXAM_KIND_CODE, EXAM_KIND_SPEC),
}
EXAM_CAUSE_KEY = "cause"  # optional finding field of an examiner: where the fault comes from; recorded for the numbers, never a reason to refuse
EXAM_CAUSES = {  # its words, each with what it means
    "task text": "the task text was wrong or a plan round changed it",
    "entry text": "the entry names this case",
    "beyond the entry text": "the entry does not name it",
    "from the fix round": "a fix task of this stage made it",
}
EXAM_CAUSE_UNKNOWN = "unknown"  # how a finding without one of these words is recorded
EXAM_CAUSES_EVENT_KEY = "finding_causes"  # report event field of an examiner: {finding id: cause}
EXAM_TEXT_KINDS = ("docs",)  # entry kinds whose result is text: the examiner checks its statements, it need not run new code
OFF_ENTRY_HEADING = "## Outside the entries (not blocking)"  # audit report section: findings outside the entries, filed to the backlog
OFF_ENTRY_SECURITY_FIELD = "off_entry_security"  # report event field: the off-entry security findings that block
OFF_ENTRY_BACKLOG_KIND = "bug"  # kind of the backlog entry of such a finding
OFF_ENTRY_BACKLOG_DONE = "a test shows that this case gives the right result: {case}"  # its done text; {case}: the finding, cut to the field's length

# the proof scripts of an examiner (exam_scripts.py) and its second look (exam_again.py)
EXAM_SCRIPTS_DIR = "exam"  # folder of a stage's work folder: `exam/<entry>/<finding id>.<ext>`, one script per blocking finding; no cleanup takes it
EXAM_SCRIPT_ENV = ("PATH", "HOME", "LANG")  # all a proof script gets of the environment, beside a TMPDIR of its own: no token, key or PIPELINE_* name
EXAM_SCRIPT_LANG = "C.UTF-8"  # its LANG when this process has none
EXAM_SCRIPT_OUTPUT_MAX = 65536  # bytes kept of the end of its output: one wrote 300 MB
EXAM_SCRIPT_SHA_KEY = (
    "script_sha256"  # field of a blocking finding, written by `cs-report write`: the hash of the script that proved it and of its helper folder
)
EXAM_READ_BYTES = 65536  # bytes of its output taken at once, and the longest first line read
EXAM_TMP_PREFIX = "exam-"  # name of the folder of one run in the scratch folder of the stage; it holds the two below and goes away with the run
EXAM_TMP_DIR, EXAM_PROOF_DIR = "tmp", "proof"  # the TMPDIR of the script; the copy of the script and its helper folder that runs
# line of the step report and of the second look's brief on a host that starts no sandbox, and on one that cannot close the network
EXAM_UNBOXED_NOTE = "The proof scripts ran without a sandbox, with the files and the network of the user: this host starts none ({why})"
EXAM_OPEN_NETWORK_NOTE = "The proof scripts ran in a sandbox with the network of the user open: this host cannot close it ({why})"
EXAM_RERUN_MARGIN_S = 60  # the reruns of one script step end this long before the time limit of the step
EXAM_SCRIPT_GONE, EXAM_SCRIPT_THERE = "GONE:", "FAULT:"  # the line a script prints beside its exit code: a crash also exits 1, and proves nothing
EXAM_SCRIPT_SAYS_MAX = 300  # characters kept of what a script printed
RERUN_FIXED, RERUN_THERE, RERUN_NOT_RUN = "fixed", "still there", "could not run"  # what the rerun of a script says about its finding
RERUN_DIFFERS = "two runs differ"  # the fourth: it showed the fault once and not the second time, so the examiner judges it
EXAM_RERUN_STEP = "exam-rerun"  # step id of the script step that reruns the scripts after the fix round, before the second look
EXAM_LATE_STEP = "exam-late"  # the same once more before the stage lands, for the entries whose scripts last ran on an older commit
# its record in the audits folder: {"head", "by": the step that wrote it, "span", "left_out", "findings": {id: {"state", "said", "finding", "was": the state
# of the rerun before, "cleared": an earlier rerun did not show the fault}}}
EXAM_RERUN_FILE = "exam-rerun-{entry}.json"
EXAM_FIX_DIFF_FILE = "exam-fix-{entry}.diff"  # beside it: what the fix round changed for the entry
EXAM_DIFF_INLINE_MAX = 30000  # a fix diff of at most this many characters stands in the brief; for a longer one the brief names its file
EXAM_LEFT_OUT_MAX = 30  # files the brief names of those the fix diff leaves out
EXAM_STILL_WAY_OUT = (  # the lead's message when a script ends a second look as FIXES, {folder}: its scripts
    "; its script still shows the fault in two runs. Fix it on the branch; when the script itself is wrong, delete it in {folder}, and an examiner judges "
    "the case. Then retry {step}: that runs the scripts again first"
)
EXAM_SCRIPT_RULE = (  # brief of both looks, {folder}: where the scripts go
    " Each finding that blocks (high or medium, ran, entry, new) needs a script that shows it: `{folder}/<finding id>.<extension>`, written with your Write "
    "tool; you may write there and in your report input, nowhere else. Its first line is a shebang (`#!/usr/bin/env ...`) with no path outside the repo "
    "behind the program. It runs the real code from the root of the repo as its working folder and makes its own input in TMPDIR, an empty "
    "folder that goes away after the run. It gets PATH, HOME, LANG and "
    "TMPDIR and no other variable, and nothing it starts runs on. "
    "The report command runs it in a sandbox where the host has one: the repo is read-only, there is no network, and HOME holds only toolchains, so input from "
    "there goes into a helper file. A write into an existing folder that git ignores (a cache) is dropped, any other write into the repo fails: "
    "do that on a copy, "
    '`git archive HEAD | tar -x -C "$TMPDIR"`. All scripts of a report together end within {seconds} seconds. Put helper files and '
    "throwaway projects in the folder `{folder}/<finding id>/`: nothing else of the scripts folder is there when the script runs, and beside the script no "
    "other file may have its name with another extension. Fault there: it prints `"
    + EXAM_SCRIPT_THERE
    + " <what it saw>` and exits 1. Fault gone: it prints `"
    + EXAM_SCRIPT_GONE
    + " <what it saw>` and exits 0. Anything else, a crash too, counts as could not run. Judge the behaviour the owner sees, not a name or a line of the code "
    "that a fix may move. The report command runs each script and refuses FIXES when one is missing or does not show its fault; after the fixes a script step "
    "runs it again, unless the script or its helper folder changed after your report."
)

FACTS_MAX_ROWS, FACTS_MAX_CHARS = 10, 6000  # of each list of facts in an examiner's brief (capped_rows.py); then it names the files

# the Done criteria of an entry over a plan-gap round (plan_criteria.py)
CRITERIA_WHOLE = "Done"  # the label of a Done text, or the part of it, that stands before its first `C<n>:`
CRITERIA_CHANGED_FILE = "criteria-changed.json"  # in the plan folder: the criteria the gap rounds changed, for the examiner's brief
CRITERIA_NEGATIONS = frozenset({"no", "not", "never", "neither", "nor", "none", "without", "unless", "except", "cannot"})
CRITERIA_SIDE_PATTERN = r"(?:scope|mutation check)\b"  # clauses that bound the work of the task and say nothing about the entry
CRITERIA_RULE = (
    "A gap may add a criterion or words to one. It may not take away, weaken or turn round a criterion that serves the entry; when such a criterion "
    "contradicts the code that is there, the criterion stands and the code is what the task changes. A Done criterion of a backlog entry may become more exact "
    "or longer, but no clause of it is removed or reversed. When one is wrong, leave it as it is and name it in your report as a gap for the lead."
)
CRITERIA_FACTS_HEAD = (
    " The plan review reworded these Done criteria of the entry; most such changes are harmless. Look for one that now says the opposite of the entry's own "
    "words, and test that case:\n"
)
CRITERIA_FACT = "- `{ref}` held: {was}\n  it became: {now}"

# what a dev or a reviewer noticed and left (excused.py)
EXCUSED_NONE, EXCUSED_ENTRY = "none", "entry"  # what a row says it goes against, beside a criterion label
EXCUSED_OPPOSITES = (("true", "false"), ("kept", "removed"), ("passes", "fails"), ("green", "red"))  # outcome words that exclude each other
EXCUSED_TOTALS = frozenset({"every", "all", "each", "always", "never", "only"})  # a clause with one of these holds without exception
EXCUSED_PARTIALS = (
    r"\b(?:any one|(?:only |just )?one of|some|sometimes|except|unless|not (?:every|all|each|always)|in most)\b"  # a behaviour that is an exception
)
EXCUSED_PLAIN = frozenset(
    [
        "also",
        "been",
        "case",
        "does",
        "from",
        "gets",
        "give",
        "gives",
        "have",
        "into",
        "just",
        "more",
        "must",
        "same",
        "such",
        "than",
        "that",
        "their",
        "them",
        "then",
        "there",
        "they",
        "this",
        "what",
        "when",
        "with",
    ]
)  # words that say nothing about the subject
EXCUSED_SHARED_MIN = 3  # content words a behaviour shares with the clause it may go against
EXCUSED_WINDOW = 6  # words on each side of a word of EXCUSED_TOTALS that say what it is about
EXCUSED_DEV_ASK = (
    ' The field "excused" lists what the change does beyond or beside the Done line, and each odd case you saw and left: [{"does": "<behaviour>", "because": '
    '"<why you left it>", "against": "none" | "entry" | "<criterion, such as C2>"}], [] when there is none. One that goes against the entry or a criterion '
    "blocks DONE: fix it, or `ESCALATE: PLAN GAP` when the task text asks for it."
)
EXCUSED_REVIEW_ASK = (
    ' The field "excused" lists each behaviour you noticed and did not report as a finding because it seemed meant: [{"does": "<behaviour>", "because": "<why '
    'it is no finding>", "against": "none" | "entry" | "<criterion, such as C2>"}], [] when there is none. One that goes against the entry or a criterion '
    "blocks PASS: make it a wrong finding, or a SPEC-CONFLICT when the task text asks for it. It is never a nit."
)
EXCUSED_FACTS_HEAD = (
    " The dev or the reviewer of this entry saw these behaviours and left them as meant. Check each against the entry, with a scenario where you doubt it:\n"
)
EXCUSED_FACT = "- {does} (left because: {because})"
EXCUSED_CLASH = " - by its words it may go against {hit}"  # added when a script sees it; no proof, so it refuses nothing

# fix tasks
FIX_LIMIT_PREFIX = "fix-limit:"  # plan check advice: a fix task adds a limit and no criterion tries it on the data of its finding
LIMIT_PATTERN = (  # a Done clause that adds a limit: the word with what makes it a new one
    r"\b(?:bounded|capped|limited) (?:by|to|at)\b|\b(?:new|a|the) (?:\w+ ){0,2}(?:cap|limit|threshold|maximum|upper bound)\b"
    r"|\b(?:at most|no more than|up to) \d|\babove the (?:cap|limit|threshold)\b"
)
LIMIT_RULE = (  # the planner's rule for a fix task
    " A fix that adds a limit, a cap, a threshold or a skip gets one criterion that tries it on the data of its finding: name the folders, files or sizes the "
    "finding names and the result the entry asks for at that size. A limit that skips the very case of the finding is no fix. The plan check advises (`"
    + FIX_LIMIT_PREFIX
    + "`) when it sees no such criterion."
)
FIX_SCOPE_PREFIX = "fix-scope:"  # plan check error: a fix plan leaves out the entry an examiner failed, or plans one it did not

__project_defaults__: dict = {
    REQUEST_REST_KEY: REQUEST_REST_MIN_CHARS,
    EXAMINER_TURNS_KEY: EXAMINER_MAX_TURNS,
}
