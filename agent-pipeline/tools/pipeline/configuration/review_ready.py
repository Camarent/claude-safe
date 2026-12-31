"""Pre-review checks of a dev's DONE: the claim map (claim_map) and the names a change removed that other files still use (fallout)."""

CLAIMS_KEY = "claims"  # status block of a dev: {claim label: test or list of tests, or a no-test answer}
STILL_USED_KEY = "still_used"  # status block of a dev: {removed name that stays in other files: the reason}
CLAIM_LABEL_PATTERN = r"\bC([1-9]\d?)(?:\s?(?:-|\u2013|\.\.)\s?C([1-9]\d?))?\b"  # a claim of the Done line (C1, C2, ...) or a range of them (C1-C4)
CLAIM_TEST_SEP = "::"  # between the test file and the test name of an answer
CLAIM_NO_TEST_PATTERN = r"no test\s*:\s*(.*)"  # the answer of a claim that no test can prove, with its reason
CLAIM_NO_REASONS = frozenset(["", "na", "nil", "no", "none", "nothing", "notest", "null", "tba", "tbd", "todo"])  # reasons that say nothing, letters only
CLAIM_SHARED_MARK = " (also named for {others})"
CLAIM_FORM = '"C1": "<test file>::<test name>" (a list for several tests), or "C1": "no test: <reason>"'

FALLOUT_MIN_CHARS = 5  # shorter names and texts are too common to say anything
FALLOUT_MAX_CHARS = 60  # a longer quoted text is prose or a whole statement
FALLOUT_MAX_FILES = 15  # a name that more other files hold is a word of the project, not a leftover
FALLOUT_MATES = 2  # a one-word text is one choice of a set when a line that uses it holds this many of the texts it stood with
FALLOUT_MAX_LINE = 1000  # a longer line is data or a bundle
# Words before a name where it is used. Any other word there (def, function, const, a type) declares it, in most languages.
USE_WORDS = frozenset(
    [
        "and",
        "as",
        "assert",
        "await",
        "case",
        "del",
        "delete",
        "echo",
        "elif",
        "else",
        "for",
        "from",
        "goto",
        "if",
        "import",
        "in",
        "include",
        "is",
        "new",
        "not",
        "or",
        "print",
        "raise",
        "require",
        "return",
        "throw",
        "typeof",
        "use",
        "using",
        "while",
        "with",
        "yield",
    ]
)

CLAIMS_DEV_NOTE = (
    f" The report's field `{CLAIMS_KEY}` says for each claim of the Done line ({{labels}}) which test proves it: {{{{{CLAIM_FORM}}}}}."
    " Name a test that turns red when the claim's code is broken, in a file that the change touches or a Test line runs."
    " A script checks the answers before the review."
)
FALLOUT_DEV_NOTE = (
    " A name or text your change removes or renames must not stay in use in other files: the report tool lists the places it finds. Fix each one, or say why"
    f' it stays in the field `{STILL_USED_KEY}` ({{"<name>": "<reason>"}}). The script skips docs and plain words: for a word the task takes out, run'
    " `git grep -n -i -w '<word>'` over the files you changed, also for comments and messages."
)
CLAIMS_COVERED = " and that a run of this task covers its file"
CLAIMS_NOT_COVERED = " (whether a run covers its file was not checked: no Test line names a file)"
CLAIMS_REVIEW_NOTE = (
    " Claim map of the dev; a script checked that each named test exists{cover}: {rows}. Spend your mutation check on"
    " these claims: break the code behind a claim and see its named test go red; do not search which test covers what. A named test that stays green, or a"
    " `no test` whose reason does not hold, is a wrong finding. A test named for several claims must turn red for each of them."
)
STILL_USED_REVIEW_NOTE = " Names the change removed that other files still use, with the dev's reason: {rows}. Judge each reason."
