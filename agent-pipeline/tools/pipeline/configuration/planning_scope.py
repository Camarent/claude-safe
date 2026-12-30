"""Scope boundary rule of the plan check (a code task whose Pattern file is a nearby shared module outside its Predicted paths) and the
Done-line phrases of the count check."""

from typing import NamedTuple

SCOPE_WARN_PREFIX = "scope-boundary:"  # warning prefix of plan_rules_scope.check_scope_boundary; plan_check.errors_of never fails on it
SCOPE_PATTERN_RE = r"(?im)^Pattern:[ \t]*`?([\w./-]+\.\w+)`?"  # the file a task's Pattern line names (group 1); its symbol after it is not read
SCOPE_BOUNDARY_RE = r"(?im)^\W*scope\s*:|\bdo not (?:touch|edit|change|modify)\b|\bdon'?t (?:touch|edit)\b"  # wording that bounds a task: a Scope: line or a do-not-touch phrase
SCOPE_NON_CODE_EXTS = (".md", ".rst", ".txt")  # a Pattern file with one of these is a document, not code: no scope advisory
FILING_PREFIX = (
    "filing-paths:"  # error prefix of plan_filing_paths.filing_path_problems: a Done line says the task edits no tracked file and a Predicted path is tracked
)
# regexes (case-insensitive) of a Done line that says the task edits no tracked file (plan_filing_paths): such a task names only paths under WORK_DIR
FILING_ONLY_PHRASES = (
    r"no tracked[- ]file (is )?(edit|change)(s|d)?",
    r"(edits|changes) no tracked file",
    r"filing[- ]only",
)


class DoneCountPhrases(NamedTuple):
    """Regexes (case-insensitive) of plan_done_counts: `same_count` matches a Done line that asks for the same test count as before; `number` and
    `commit_hash` are what that line must carry instead; `commit_count` matches a Done line that asks for one or N commits; `stage_branch` is what
    that line must name."""

    same_count: tuple[str, ...]
    number: str
    commit_hash: str
    commit_count: str
    stage_branch: str


DONE_COUNT = DoneCountPhrases(
    same_count=(
        r"\bsame (?:test )?count\b",
        r"\bsame number of tests\b",
        r"\bas many tests as before\b",
        r"\btests? count (?:is |stays |remains )?unchanged\b",
        r"\b(?:test )?count (?:is |stays |remains )?(?:the )?same\b",
    ),
    number=r"(?<!\w)\d+",  # a standalone number; the digit of a label such as C1 is not one
    commit_hash=r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b",  # a hex word with a digit, 7 to 40 long
    commit_count=r"\b(?:one|a single|single|n|\d+)\s+commits?\b",
    stage_branch=r"\bstage branch\b",
)  # a Done line that asks for a commit count or a same test count without a number is unverifiable (plan_done_counts.check_done_counts)


class ExitClausePhrases(NamedTuple):
    """Regexes (case-insensitive) of plan_check_scope.check_exit_clause: `all_zero` matches a Done clause that asks exit 0 of every step; `excepted` marks a
    clause that names an exception; `exits_nonzero` matches a step that exits 1 by design."""

    all_zero: str
    excepted: str
    exits_nonzero: str


EXIT_CLAUSE = ExitClausePhrases(
    all_zero=r"\b(?:all|every|each)\b[^.;\n]{0,80}\bexits?\s+(?:with\s+)?(?:code\s+)?0\b[^.;\n]*",
    excepted=r"\b(?:except|but|apart from|other than|unless)\b",
    exits_nonzero=r"\bprepare[-_]repo(?:\.py)?\b[^.;\n]{0,40}(?:--check|\bcheck\b)",  # it exits 1 on a repo that is not prepared yet
)
