"""Report marks: the keys and types of a report's status block and stored marks, finding severities, the status block fence and ask text, and the nits answer keys."""

from .handoff import HANDOFF_KEY, HANDOFF_SHAPE
from .review_ready import CLAIMS_KEY, STILL_USED_KEY

FINDING_SKIP_PATTERN = r"^\W*(?:VERDICT\s*:|REPORT\s+a\d+|wrong\W*\d+)"  # lines that are no finding: the VERDICT line, the counts line `wrong N, risky N, nit N`, the `REPORT aNN` line; verdicts.py compiles it (re.I)
# status block: one fenced JSON object in a report (report_marks.py reads it, verdicts.status_block parses it)
STATUS_FENCE = "json status"  # info string of the fence: a line ```json status opens it, a line ``` closes it
EVENT_MARKS_KEY = "marks"  # report event field: the marks of the report (report_marks.record_marks)
STATUS_KEYS_TEXT = (  # the keys of the JSON object a report starts from, for the ask below
    'Mark keys and shapes: counts {"wrong": int, "risky": int, "nit": int}; plan_error str; '
    'spec_conflict str; plan_gap {"cause": str, "text": str}; no_fix str; need str; '
    'check_error bool; nit_only bool; gates_line bool; escalate_reason str; gate {"kind": str, "why": str}; '
    "local_down bool; gap_tasks int; retro [[kind, text]]; diff_sha str; "
    'findings [{"severity": "wrong" | "risky" | "inherited" | "nit", "file": str, "line": int, "text": str}], one object per finding, '
    'with an "id" of its own ("F1") on a wrong or risky one, and with "area": "security" added when it is a security class; '
    "the counts then come from this list (inherited counts in none). "
    'unchecked ["<part of your work your turn cap stopped you from checking>"] of a reviewer or an auditor, the only place a script reads it: '
    "after the warning of the cap a PASS or CLEAN with an entry does not count; a normal limit of your method, such as a sample, stands in the text. "
    "claims {claim: test or list of tests} and still_used {name: reason} of a dev. "
    'excused [{"does": text, "because": text, "against": "none" | "entry" | "C2"}] of a dev or a reviewer, as your brief asks. '
    'escalate_kind "stuck" | "size" of a dev that escalates without a PLAN GAP: size when only work is left (turns, context, time or the size of the task). '
    "Leave out a mark you did not find."
)
# The instruction for a report written with the tool (REPORT_WRITE_CMD).
# {what}: the report, {source}: its input file, {command}: the call, {allowed}: the verdict words.
REPORT_TOOL_ASK = (
    "Write {what} in two steps. First write the file {source} with your file tool, never with a shell command: one JSON object "
    "with the key verdict ({allowed}) and the keys of the marks you found, then the report text. "
    "Then run `{command}` as it stands: it reads that file and writes the report. "
    "The tool writes the VERDICT line and the status block: leave both out of the text. "
    "When it refuses the report, it names the wrong field: correct that in the file and run the command again. "
)
REPORT_PLACE_NOTE = (  # dev brief in a job worktree: a small model wrote its report input next to the worktrees instead
    "Your report input file is the one file you write outside your job worktree. It belongs in `{folder}`, not below `{worktrees}`: copy its path from the "
    "end of this brief."
)
# mark names: the keys of a report's marks (report event field EVENT_MARKS_KEY) and of its status block
MARK_VERDICT = "verdict"  # status block only: the verdict word, one of VERDICT_STRICTNESS
MARK_COUNTS = "counts"  # {"wrong": int, "risky": int, "nit": int}: the reviewer counts line
MARK_PLAN_ERROR = "plan_error"  # str: the PLAN-ERROR line text
MARK_SPEC_CONFLICT = "spec_conflict"  # str: the SPEC-CONFLICT line text
MARK_PLAN_GAP = "plan_gap"  # {"cause": str, "text": str}: the ESCALATE PLAN GAP line
MARK_NO_FIX = "no_fix"  # str: the NO FIX line reason
MARK_NEED = "need"  # str: the merger NEED line text
MARK_CHECK_ERROR = "check_error"  # bool: a CHECK-ERROR line
MARK_NIT_ONLY = "nit_only"  # bool: counts with nits only
MARK_GATES_LINE = "gates_line"  # bool: a Gates: line
MARK_ESCALATE_REASON = "escalate_reason"  # str: the ESCALATE reason ("" when none)
MARK_ESCALATE_KIND = "escalate_kind"  # status block only: what stopped a dev that reports ESCALATE, one of ESCALATE_KINDS (report_write)
ESCALATE_STUCK = "stuck"  # a test stays red, or the dev sees no way to do a part
ESCALATE_SIZE = "size"  # only work is left: turns, context, time or the size of the task
ESCALATE_KINDS = (ESCALATE_STUCK, ESCALATE_SIZE)
MARK_GATE = "gate"  # {"kind": str, "why": str}: the judge FAIL line
MARK_LOCAL_DOWN = "local_down"  # bool: the local model down marker
FINDINGS_KEY = "findings"  # status block only: the list of findings (findings.py); the counts of the block derive from it
SEVERITY_WRONG = "wrong"  # a finding: a defect the diff must fix (a FAIL)
SEVERITY_RISKY = "risky"  # a finding: the diff introduces a risk (a FAIL)
SEVERITY_INHERITED = "inherited"  # a finding the base already had: no count, never blocks a PASS
SEVERITY_NIT = "nit"  # a finding: optional, counted as nit, never blocks a PASS
SEVERITIES = (SEVERITY_WRONG, SEVERITY_RISKY, SEVERITY_INHERITED, SEVERITY_NIT)  # the severity words of a finding
FINDING_AREA_SECURITY = "security"  # the optional area of a finding in a security class
MARK_FINDINGS_ERROR = "findings_error"  # str: why the status block's findings are malformed or missing under risky or nit counts ("" when they are fine)
FINDINGS_ERROR_REASON = "findings: malformed or missing list in the status block, no PASS"  # verdict reason of a malformed findings list
FINDINGS_BLOCK_REASON = "findings: a wrong or risky finding in the status block, no PASS"  # verdict reason of a PASS a wrong or risky finding blocks
FINDINGS_OVER_FAIL_REASON = "findings: only inherited and nit findings in the status block, PASS over the FAIL line"  # verdict reason of that PASS
FINDINGS_OVER_CLEAN_REASON = "findings: a wrong or risky finding in the status block of an audit, FIXES over the CLEAN line"  # verdict reason of that FIXES
MARK_GAP_TASKS = "gap_tasks"  # status block only: int, the GAP-TASKS count of a plan review
MARK_RETRO = "retro"  # status block only: list of [kind, text] pairs, the RETRO signals of retro-numbers.md
MARK_NITS_ANSWERS = "nits_answers"  # status block only: list of {"id", "answer": fix|drop, "reason"}, one per offered nits item (audit_intake)
ANSWER_FIX, ANSWER_DROP = "fix", "drop"  # the two answers an audit gives a nits item
FINDING_ID_KEY = "id"  # a finding of an audit or a review: the id a fix plan, the re-audit and the next review round answer it by
FINDING_ID_PATTERN = r"[A-Za-z][\w.-]*"  # the form of that id
MARK_EARLIER = "earlier"  # status block only: list of {"id", "answer", "reason"} of a re-audit or a later review round, one per earlier finding (open_findings)
ANSWER_FIXED, ANSWER_OPEN, ANSWER_WRONG = "fixed", "open", "wrong finding"  # the answers a re-audit gives an earlier finding
EARLIER_ANSWERS = (ANSWER_FIXED, ANSWER_OPEN, ANSWER_WRONG)
MARK_DROPPED = "dropped"  # status block only: list of {"id", "reason"} of a fix plan, one per finding it leaves out as wrong (open_findings)
MARK_CRITERIA_CHANGED = "criteria_changed"  # status block only: list of {"id", "reason"} of an architect, one per criterion a gap round changed (plan_criteria)
MARK_EXCUSED = "excused"  # status block only: list of {"does", "because", "against"} of a dev or a reviewer: behaviour it saw and left (excused.py)
NITS_MISSING_KEY = "nits_missing"  # report event field: the offered nits ids an audit left unanswered (audit_intake); absent when none
NITS_RETRY_KEY = "nits_retry"  # retry event field: the one free re-run of an audit for its missing nits answers (audit_intake)
MARK_EXAMINATION = "examination"  # status block only: {"status": word, "findings": [finding], "pairs": [text]} of an examiner report (examiner.judge)
MARK_MANUAL = (
    "manual"  # status block only: list of {"item": int, "answer": one of MANUAL_ANSWERS, "evidence": text}, one per item an acceptance reviewer judged
)
MANUAL_ANSWERS = ("PASS", "FAIL", "UNKNOWN")  # UNKNOWN: only a person can judge the item
MARK_SOURCE = "source"  # stored marks only: where the marks came from, SOURCE_BLOCK or SOURCE_TEXT
SOURCE_BLOCK = "block"  # the marks hold a status block of the report
SOURCE_TEXT = "text"  # the marks were read from the report text (no status block, or an old event)
MARK_KEYS = (
    MARK_COUNTS,
    MARK_PLAN_ERROR,
    MARK_SPEC_CONFLICT,
    MARK_PLAN_GAP,
    MARK_NO_FIX,
    MARK_NEED,
    MARK_CHECK_ERROR,
    MARK_NIT_ONLY,
    MARK_GATES_LINE,
    MARK_ESCALATE_REASON,
    MARK_GATE,
    MARK_LOCAL_DOWN,
    MARK_FINDINGS_ERROR,
)
# the Python type each block field and stored mark must have; a wrong type drops that field alone
MARK_TYPES = {
    MARK_COUNTS: dict,
    MARK_PLAN_ERROR: str,
    MARK_SPEC_CONFLICT: str,
    MARK_PLAN_GAP: dict,
    MARK_NO_FIX: str,
    MARK_NEED: str,
    MARK_CHECK_ERROR: bool,
    MARK_NIT_ONLY: bool,
    MARK_GATES_LINE: bool,
    MARK_ESCALATE_REASON: str,
    MARK_GATE: dict,
    MARK_LOCAL_DOWN: bool,
    MARK_FINDINGS_ERROR: str,
    MARK_GAP_TASKS: int,
    MARK_RETRO: list,
    MARK_NITS_ANSWERS: list,
    MARK_EXAMINATION: dict,
    MARK_MANUAL: list,
    MARK_EARLIER: list,
    MARK_DROPPED: list,
    MARK_CRITERIA_CHANGED: list,
    MARK_EXCUSED: list,
    MARK_ESCALATE_KIND: str,
    CLAIMS_KEY: dict,
    STILL_USED_KEY: dict,
    HANDOFF_KEY: object,  # a list or a word: mark_shapes alone judges it
}
MARK_SHAPES = {  # what a refused list of these marks must look like (report_write)
    MARK_EARLIER: f'a list of {{"id", "answer": one of {", ".join(EARLIER_ANSWERS)}, "reason": text}}',
    MARK_DROPPED: 'a list of {"id", "reason": text}',
    MARK_CRITERIA_CHANGED: 'a list of {"id", "reason": text}',
    MARK_EXCUSED: 'a list of {"does": text, "because": text, "against": "none", "entry" or a criterion such as "C2"}',
    MARK_ESCALATE_KIND: f"one of {', '.join(ESCALATE_KINDS)}",
    CLAIMS_KEY: "an object {claim: text or list of texts}",
    STILL_USED_KEY: "an object {name: reason}",
    HANDOFF_KEY: HANDOFF_SHAPE,
}

SEVERE_PATTERN = r"\b(FAIL|blocker|should-fix|should fix|critical|high|medium|must|wrong|risky)\b"  # severity words of the auditor ranks (agents/sec-auditor.md) plus the FAIL marks; audit_phases compiles it (re.I)
BLOCKING_RANKS = ("blocker", "should-fix", "should fix", "critical", "high", "medium", "wrong", "risky")  # the ranks of an audit finding that make a FIXES
NEED_MAX = 200  # the longest merger NEED text kept (verdicts merger reason, report_marks text mark)
