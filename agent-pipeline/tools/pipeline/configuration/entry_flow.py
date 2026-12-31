"""Entry settings: what each step of a backlog entry's flow reads and writes (its line in the briefs, its card, its probe, its examiner,
its dev session), with their project setting defaults (gathered into PROJECT_DEFAULTS through `__project_defaults__`)."""

from .models import MODEL_SONNET

# switches: each one false gives the flow without that step
ENTRY_BRIEFS_KEY = "entry_briefs"  # the entry line and its card go into the dev, reviewer, audit and fix-plan briefs
ENTRY_PROBE_KEY = "entry_probe"  # cs-plan run probes each entry before the architect and writes its card
ENTRY_EXAMINER_KEY = "entry_examiner"  # the last phase of a feature runs one examiner per entry beside its audits
ENTRY_PAIRS_KEY = "entry_pairs_examiner"  # one more examiner looks at how the entries of a feature meet; off until its value is measured
ENTRY_SESSION_KEY = "entry_session"  # a dev goes on in the finished session of the same entry; off until its cost is measured
SESS_RESUMED = "resumed"  # metrics session field of such a run
OFF_ENTRY_SECURITY_KEY = "off_entry_security_blocks"  # a critical or high security finding outside the entries still asks for a fix
FIX_CLASS_KEY = "fix_class_check"  # a fix plan names the fault class and its other sites, checked by script
FIX_COVER_KEY = "fix_cover_check"  # a fix plan names every audit report that asked for fixes, checked by script
FIX_COVER_PREFIX = "fix-cover:"  # plan check error: an audit said FIXES and no task of the fix plan answers it
ANSWERS_HEADER = "Answers"  # task file header `Answers: audit-sec`: the audit reports whose findings the fix task fixes
ANSWERS_ASK = f"`{ANSWERS_HEADER}: <audit step>`"  # how a fix-plan brief asks for that header; a brief without it was written before the check existed
DROPPED_HEADER = "Dropped"  # task file header `Dropped: audit-sec - <reason>`: the audit report the fix plan leaves out as wrong, with the reason
REQUEST_ENTRIES_KEY = "request_entries"  # cs-plan run writes the entries file of a feature that has none, from its request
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

# models and limits
EXAMINER_MODEL_KEY = "examiner_model"  # model of the examiner sessions
UNCHECKED_BLOCKS_KEY = "examiner_unchecked_blocks"  # true: an entry with a scenario nobody could run asks the lead instead of only being shown
UNEXAMINED_STAYS_KEY = "examiner_unexamined_stays"  # an entry no scenario of which could run stays in the backlog, blocked, when the loop lands it
PROBE_MODEL_KEY = "probe_model"  # model of the probe sessions
EXAMINER_TURNS_KEY = "examiner_max_turns"  # `claude --max-turns` of an examiner session
PROBE_TURNS_KEY = "probe_max_turns"  # `claude --max-turns` of a probe session
ENTRY_SESSION_CONTEXT_KEY = "entry_session_max_context"  # most context tokens of a session that a dev still goes on in
EXAMINER_MAX_TURNS = 80  # default of EXAMINER_TURNS_KEY, 0 = no cap: the cap of the auditors' rerun, as it runs six or more scenarios and a cut loses its reply
PROBE_MAX_TURNS = 80  # default of PROBE_TURNS_KEY, 0 = no cap: a probe is the same agent with the same method as the examiner
ENTRY_SESSION_MAX_CONTEXT = 80000  # default of ENTRY_SESSION_CONTEXT_KEY: below the 100k step where a Haiku token costs more
PROBE_EFFORT = "medium"  # effort of a probe session
PROBE_STEP_PREFIX = "probe-"  # session id prefix of a probe in metrics.jsonl
PROBE_PARALLEL = 3  # most probe sessions at one time
PROBE_SKIP_KINDS = ("nit", "docs", "feature")  # entry kinds without a probe: too small for one, or a big job with its own brief

ENTRY_ID_PATTERN = r"\bL\d+\b"  # an entry id in a task title or an `Entry:` header
ENTRY_HEADER = "Entry"  # task file header `Entry: L12`: the entry of a task whose title names none (a fix task)

# the entry card: .work/<feature>/cards/<id>.md
CARDS_DIR = "cards"  # the folder of the cards in the feature folder
CARD_SCENARIOS = "Scenarios"  # card section: input and expected result of each scenario
CARD_SEAMS = "Seams"  # card section: the existing code that consumes, filters or rewrites what the change makes
CARD_DECISIONS = "Decisions"  # card section: the choices the entry leaves open, each run or not checked
CARD_REPRODUCTION = "Reproduction"  # card section: the command that shows the problem, and its real output
CARD_FINISH = "Finish phase"  # card section: what the change meets when the feature closes
CARD_SPEC_FINDINGS = "Spec findings"  # card section a script adds: what an examiner found wrong in the card itself
CARD_SECTIONS = ("Intent", CARD_REPRODUCTION, CARD_SCENARIOS, CARD_SEAMS, CARD_FINISH, "Open classes", CARD_DECISIONS)  # the sections a probe writes
CARD_REQUIRED = (CARD_REPRODUCTION, CARD_SCENARIOS, CARD_SEAMS)  # a reply without one of these is no card
CARD_RAN = "[ran]"  # mark of a card line that was proved by running code
CARD_NOT_CHECKED = "[not checked]"  # mark of a card line nobody ran
CARD_NOT_WALKED = f"- the probe did not walk the finish phase {CARD_NOT_CHECKED}"  # the line a script writes for a missing finish section
CARD_RESEARCH_LINE = "Status: research"  # card line: the entry needs facts first, so a research task comes before its design
CARD_KEY = "card"  # field of a probe report: {section of CARD_SECTIONS: [point]}
CARD_RESEARCH_KEY = "research"  # field of a probe report: true puts the CARD_RESEARCH_LINE above the card
CARD_MAX_CHARS = 9000  # most card characters one brief carries; the brief names the file for the rest

# examiner steps and their findings
EXAMINER_STEP_PREFIX = "audit-exam-"  # step id prefix of the examiner of one entry (`audit-exam-L12`): an audit step by its prefix
EXAM_AGAIN_SUFFIX = "-2"  # step id suffix of the second look, after the fix round
PAIRS_STEP = "audit-exam-pairs"  # step id of the examiner of the entry pairs
PAIRS_KEY = "pairs"  # key of the examination of PAIRS_STEP: each pair with what was run and seen
EXAM_MET, EXAM_PARTLY, EXAM_NOT_MET = "met", "partly met", "not met"  # the status words of an examination
EXAM_NOT_CHECKED = "not checked"  # the status when no scenario could be run
EXAM_STATUSES = (EXAM_MET, EXAM_PARTLY, EXAM_NOT_MET, EXAM_NOT_CHECKED)
UNCHECKED_KEY = "unchecked"  # key of an examination, and of its report event: the scenarios that could not be run, each with the command and its error
UNCHECKED_RAN_KEY = "unchecked_ran"  # key of a second examination: the unchecked scenarios of the first one that ran this time, copied word for word
UNEXAMINED_KEY = "unexamined"  # key of an examiner's report event: true when it could run no scenario of the entry
UNEXAMINED_REASON = "landed, but nothing of it could be checked here: {text}"  # why such an entry stays in the backlog, blocked
READ_ONLY_FAULT = "read, not run: {text}"  # how a high or medium fault of the entry that was only read is listed under UNCHECKED_KEY
UNCHECKED_LINE = "NOT CHECKED: {entry}: {text}"  # how the PR body and the end message show one of them
EXAM_BLOCKING_SEVERITIES = ("high", "medium")  # a finding of these severities blocks the entry when it was reproduced
EXAM_SEVERITIES = (*EXAM_BLOCKING_SEVERITIES, "low")
EXAM_RAN = "ran"  # the finding was reproduced by running code; anything else was only read
EXAM_READ = "read"  # the other word: the finding was only read
EXAM_KIND_CODE = "code"  # the finding is about the code
EXAM_KIND_SPEC = "spec"  # the finding is about the entry's card or task text, not the code
EXAM_SCOPE_ENTRY = "entry"  # the finding is inside the entry; anything else goes to the backlog
EXAM_SCOPE_OTHER = "other"  # the finding is outside the entry
EXAM_WORDS = {  # finding fields and the words each may hold; a finding with another word is no proof
    "severity": EXAM_SEVERITIES,
    "how": (EXAM_RAN, EXAM_READ),
    "scope": (EXAM_SCOPE_ENTRY, EXAM_SCOPE_OTHER),
    "kind": (EXAM_KIND_CODE, EXAM_KIND_SPEC),
}
EXAM_TEXT_KINDS = ("docs",)  # entry kinds whose result is text: the examiner checks its statements, it need not run new code
OFF_ENTRY_HEADING = "## Outside the entries (not blocking)"  # audit report section: findings outside the entries, filed to the backlog
OFF_ENTRY_SECURITY_FIELD = "off_entry_security"  # report event field: the off-entry security findings that block
OFF_ENTRY_BACKLOG_KIND = "bug"  # kind of the backlog entry of such a finding
OFF_ENTRY_BACKLOG_DONE = "the case in {report} gives the right result"  # its done text; {report} is the report file name

# fix tasks
FAULT_CLASS_HEADER = "Fault-class"  # fix task header: the class of the fault, not the one instance
OTHER_SITES_HEADER = "Other-sites"  # fix task header: every other place of that class, or `none - <how it was searched>`
FIX_CLASS_PREFIX = "fix-class:"  # plan check error: a fix task without those headers, or that leaves a named site out
FIX_SCOPE_PREFIX = "fix-scope:"  # plan check error: a fix plan leaves out the entry an examiner failed, or plans one it did not
ENTRY_SPLIT_PREFIX = "entry-split:"  # plan check warning with ENTRY_SESSION_KEY on: tasks of one entry that can run side by side, so they get no shared session
ENTRY_RESEARCH_PREFIX = "entry-research:"  # plan check error: a research entry whose design task does not wait for its research task
DONE_DESIGN_PREFIX = "done-design:"  # plan check error: a Done line fixes the design of an entry that has a card
SUGGESTION_FIELD = "Suggestion"  # task file line for a design idea: the dev may choose another one
NO_SESSION_RE = r"No conversation found"  # the claude error text for a --resume id it cannot find

__project_defaults__: dict = {
    ENTRY_BRIEFS_KEY: True,
    ENTRY_PROBE_KEY: False,  # off until a real run shows it helps: its experiment ended below its own pass mark (2026-12-30)
    ENTRY_EXAMINER_KEY: True,
    ENTRY_PAIRS_KEY: False,
    ENTRY_SESSION_KEY: False,
    OFF_ENTRY_SECURITY_KEY: True,
    REQUEST_ENTRIES_KEY: True,
    REQUEST_REST_KEY: REQUEST_REST_MIN_CHARS,
    FIX_COVER_KEY: True,
    FIX_CLASS_KEY: False,  # off: its header check stopped three runs and has no recorded catch (2026-12-31)
    UNCHECKED_BLOCKS_KEY: False,
    UNEXAMINED_STAYS_KEY: True,
    EXAMINER_MODEL_KEY: MODEL_SONNET,
    PROBE_MODEL_KEY: MODEL_SONNET,
    EXAMINER_TURNS_KEY: EXAMINER_MAX_TURNS,
    PROBE_TURNS_KEY: PROBE_MAX_TURNS,
    ENTRY_SESSION_CONTEXT_KEY: ENTRY_SESSION_MAX_CONTEXT,
}
