"""Verdict words, role names, the role table (allowed verdicts) and the auditor names."""

from .merge_steps import (
    BATCH_KEY_PREFIX,
    CLOSE_ID_PREFIX,
    CLOSE_WHY_REPAIR,
    FIX_GATE_BATCH_STEP_PREFIX,
    FIX_GATE_KEY_STEP_PREFIX,
    FIX_GATE_STEP_PREFIX,
    GATE_NOT_START_MARK,
    GATE_NOT_START_RC,
    MERGE_BATCH_STEP_PREFIX,
    MERGE_CONFLICT_MARK,
    MERGE_FIX_TRIES,
    MERGE_KEY_STEP_PREFIX,
    MERGE_RED_MARK,
    MERGE_REPEAT_SUFFIX,
    MERGE_STEP_PREFIX,
    WAVE_KEY_PREFIX,
)
from .status_marks import (
    ANSWER_DROP,
    ANSWER_FIX,
    EVENT_MARKS_KEY,
    FINDING_AREA_SECURITY,
    FINDING_SKIP_PATTERN,
    FINDINGS_BLOCK_REASON,
    FINDINGS_ERROR_REASON,
    FINDINGS_KEY,
    FINDINGS_OVER_FAIL_REASON,
    MARK_CHECK_ERROR,
    MARK_COUNTS,
    MARK_DIFF_SHA,
    MARK_ESCALATE_REASON,
    MARK_EXACT_FIX,
    MARK_FINDINGS_ERROR,
    MARK_GAP_TASKS,
    MARK_GATE,
    MARK_GATES_LINE,
    MARK_KEYS,
    MARK_LOCAL_DOWN,
    MARK_NEED,
    MARK_NIT_ONLY,
    MARK_NITS_ANSWERS,
    MARK_NO_FIX,
    MARK_PLAN_ERROR,
    MARK_PLAN_GAP,
    MARK_RETRO,
    MARK_SOURCE,
    MARK_SPEC_CONFLICT,
    MARK_TYPES,
    MARK_VERDICT,
    NITS_MISSING_KEY,
    NITS_RETRY_KEY,
    SEVERITIES,
    SEVERITY_INHERITED,
    SEVERITY_NIT,
    SEVERITY_RISKY,
    SEVERITY_WRONG,
    SOURCE_BLOCK,
    SOURCE_TEXT,
    STATUS_BLOCK_ASK,
    STATUS_FENCE,
)
from .step_texts import (
    CHECK_ERROR_REASON,
    DEV_COMMITS_NOTE,
    DOCFIX_WHY,
    E1_LETTER_RE,
    E1_WHY,
    EMPTY_DIFF_WHY,
    ENV_REPAIR_WHY,
    ESCALATION_GATE_WHY,
    FEATURE_LOCK,
    KILLED_RC,
    LOCAL_MODEL_DOWN_MARKER,
    NO_COMMIT_NOTE,
    NO_DIFF_NOTE,
    NO_REPORT_REASON,
    NO_TEST_NOTE,
    NO_VERDICT_REASON,
    NON_AGENT_STEP_PREFIXES,
    NOT_GREEN_SKIP_NOTES,
    PREFLIGHT_WHY,
    PREREVIEW_WHY,
    QUALITY_RUN_WHY,
    REAUDIT_OLDER_HEADING,
    RELATED_TESTS_OFF_LINE,
    RELATED_TESTS_WHY,
    RESEARCH_APPLY_WHY,
    RETRY_NOTE_FLAG,
    RETRY_NOTE_RULE,
    REVIEW_CHECK_TMP_PREFIX,
    ROUTE_PREFIX,
    STUB_REASON,
    TASK_GATES_WHY,
    TEST_RUN_WHY,
    UNCLEAR_REASONS,
    UNLOGGED_WHY,
    UNREPORTED_RERUN_NOTE,
    VERIFY_WHY,
    WIP_SUBJECT,
)

__all__ = [
    "ANSWER_DROP",
    "ANSWER_FIX",
    "EVENT_MARKS_KEY",
    "FINDINGS_BLOCK_REASON",
    "FINDINGS_ERROR_REASON",
    "FINDINGS_KEY",
    "FINDINGS_OVER_FAIL_REASON",
    "FINDING_AREA_SECURITY",
    "FINDING_SKIP_PATTERN",
    "MARK_CHECK_ERROR",
    "MARK_COUNTS",
    "MARK_DIFF_SHA",
    "MARK_ESCALATE_REASON",
    "MARK_EXACT_FIX",
    "MARK_FINDINGS_ERROR",
    "MARK_GAP_TASKS",
    "MARK_GATE",
    "MARK_GATES_LINE",
    "MARK_KEYS",
    "MARK_LOCAL_DOWN",
    "MARK_NEED",
    "MARK_NITS_ANSWERS",
    "MARK_NIT_ONLY",
    "MARK_NO_FIX",
    "MARK_PLAN_ERROR",
    "MARK_PLAN_GAP",
    "MARK_RETRO",
    "MARK_SOURCE",
    "MARK_SPEC_CONFLICT",
    "MARK_TYPES",
    "MARK_VERDICT",
    "NITS_MISSING_KEY",
    "NITS_RETRY_KEY",
    "SEVERITIES",
    "SEVERITY_INHERITED",
    "SEVERITY_NIT",
    "SEVERITY_RISKY",
    "SEVERITY_WRONG",
    "SOURCE_BLOCK",
    "SOURCE_TEXT",
    "STATUS_BLOCK_ASK",
    "STATUS_FENCE",
    "BATCH_KEY_PREFIX",
    "CLOSE_ID_PREFIX",
    "CLOSE_WHY_REPAIR",
    "FIX_GATE_BATCH_STEP_PREFIX",
    "FIX_GATE_KEY_STEP_PREFIX",
    "FIX_GATE_STEP_PREFIX",
    "GATE_NOT_START_MARK",
    "GATE_NOT_START_RC",
    "MERGE_BATCH_STEP_PREFIX",
    "MERGE_CONFLICT_MARK",
    "MERGE_FIX_TRIES",
    "MERGE_KEY_STEP_PREFIX",
    "MERGE_RED_MARK",
    "MERGE_REPEAT_SUFFIX",
    "MERGE_STEP_PREFIX",
    "WAVE_KEY_PREFIX",
    "CHECK_ERROR_REASON",
    "DEV_COMMITS_NOTE",
    "DOCFIX_WHY",
    "E1_LETTER_RE",
    "E1_WHY",
    "EMPTY_DIFF_WHY",
    "ENV_REPAIR_WHY",
    "ESCALATION_GATE_WHY",
    "FEATURE_LOCK",
    "KILLED_RC",
    "LOCAL_MODEL_DOWN_MARKER",
    "NON_AGENT_STEP_PREFIXES",
    "NOT_GREEN_SKIP_NOTES",
    "NO_COMMIT_NOTE",
    "NO_DIFF_NOTE",
    "NO_REPORT_REASON",
    "NO_TEST_NOTE",
    "NO_VERDICT_REASON",
    "PREFLIGHT_WHY",
    "PREREVIEW_WHY",
    "QUALITY_RUN_WHY",
    "REAUDIT_OLDER_HEADING",
    "RELATED_TESTS_OFF_LINE",
    "RELATED_TESTS_WHY",
    "RESEARCH_APPLY_WHY",
    "RETRY_NOTE_FLAG",
    "RETRY_NOTE_RULE",
    "REVIEW_CHECK_TMP_PREFIX",
    "ROUTE_PREFIX",
    "STUB_REASON",
    "TASK_GATES_WHY",
    "TEST_RUN_WHY",
    "UNCLEAR_REASONS",
    "UNLOGGED_WHY",
    "UNREPORTED_RERUN_NOTE",
    "VERIFY_WHY",
    "WIP_SUBJECT",
]

# verdict words (first line of a report: `VERDICT: X`)
# PASS_WITH_MANUAL (acceptance step: every automatic check passed, only `eyes:` (MANUAL) items remain for the human reviewer; the driver counts it as passed) is in the tuple: bandit B105 flags a string assigned to a name that contains PASS
PASS, FAIL, DONE, ESCALATE, BLOCKED, PASS_WITH_MANUAL = "PASS", "FAIL", "DONE", "ESCALATE", "BLOCKED", "PASS-WITH-MANUAL"
NEED = "NEED"  # merger status line `NEED: <what>`: a denied commit or missing brief item; the verdict is BLOCKED, the stage is flagged
CLEAN, FIXES = "CLEAN", "FIXES"  # auditors
LANDED, MISSING = "LANDED", "MISSING"  # architect checking a fix
PLAN_ERROR = "PLAN-ERROR"  # reviewer report line `PLAN-ERROR: <what to fix in which task file>`: the task file (a Done-line symbol or path) is wrong, not the dev; the architect fixes it, no dev retry
SPEC_CONFLICT = "SPEC-CONFLICT"  # reviewer report line `SPEC-CONFLICT: <Done line text and the plan or code path it contradicts>`: the lead amends the task file (ask_main), no dev round, no failed round
# reviewer report line `EXACT-FIX: <file>:<line> <replacement text>`: a one-line exact fix; a FAIL past the Haiku rework limit with it gets one Sonnet dev round, without it BLOCKED
EXACT_FIX_LINE = r"^\s*EXACT-FIX:\s*(\S+):(\d+)\s+(\S.*?)\s*$"
SKIPPED = "SKIPPED"  # script step that did not do its work (local pre-review skipped): never a pass
MISSING_HARNESS_PHRASES = (  # lowercase whole phrases of a dev ESCALATE reason that name a missing harness or fixture: one Haiku retry, then a plan gap for the lead (triggers.missing_harness_escalate, read by e1.is_missing_harness and steps._after_dev_other); no Sonnet. Only "missing"/"is missing" forms: "no harness changes needed" is not a gap
    "missing harness",
    "harness is missing",
    "missing fixture",
    "fixture is missing",
)

# role names
DEV, REVIEWER, MERGER, TESTER, WEB_TESTER, DOCS_WRITER, OPS, SCRIPT, PUBLISHER, ARCHITECT = (
    "dev",
    "reviewer",
    "merger",
    "tester",
    "web-tester",
    "docs-writer",
    "ops",
    "script",
    "publisher",
    "architect",
)
SCOUT = "scout"  # read-only research: writes its report to the task's Outputs: path (research_apply.py)
FIXER = "fixer"  # fixer agent: one session on a paused driver's open ask, then the driver relaunches (fixer.md)
PLAN_REVIEWER = "plan-reviewer"  # plan review agent (plan_review) and the role its route row names
FINAL_DOCS = "final-docs"  # role of the final-docs docs-writer step (PROVIDER_ROUTES row)
FIX_PLAN = "fix-plan"  # step id prefix of a fix-plan architect round, and the role its route row names
MODEL_HAIKU, MODEL_SONNET, MODEL_OPUS = "haiku", "sonnet", "opus"  # model names of `claude --model` and the agent files
UX_REVIEWER = "ux-reviewer"
FRESHNESS_AUDITOR = "freshness-auditor"  # docs freshness audit: one Haiku pass per feature at its finish phase (no escalation)
AUDITORS = ("sec-auditor", "arch-auditor", UX_REVIEWER, FRESHNESS_AUDITOR)
AUDITOR_ESCALATE = ("sec-auditor", "arch-auditor")  # auditors that start on a cheaper model and may answer ESCALATE (unfinished areas) to get one Opus rerun
AUDITOR_START_MODEL = {
    "sec-auditor": MODEL_SONNET,
    "arch-auditor": MODEL_SONNET,
}  # first-pass model of an escalating auditor (owner 2026-11-08: sec was Opus); effort high still means Opus
AUDITOR_ESCALATE_MODEL = MODEL_OPUS  # model of the rerun after an auditor ESCALATE
AUDIT_ESCALATE_SUFFIX = "-opus"  # step id suffix of that rerun (audit-sec-opus); its report overwrites the first pass report

ROLES = {  # role -> (allowed verdicts, safe verdict when the report is unclear)
    DEV: ((DONE, ESCALATE, BLOCKED), BLOCKED),
    REVIEWER: ((PASS, FAIL, ESCALATE), FAIL),
    MERGER: ((DONE, FAIL, BLOCKED), FAIL),  # BLOCKED: a NEED (denied commit, missing brief) or a conflict-resolve that cannot resolve; the lead is asked
    TESTER: ((PASS, FAIL), FAIL),
    WEB_TESTER: ((PASS, FAIL, BLOCKED), FAIL),  # BLOCKED: the UI check could not run or was partial (verdicts.py)
    DOCS_WRITER: ((DONE, BLOCKED), BLOCKED),
    OPS: ((DONE, FAIL, BLOCKED), BLOCKED),  # the push / index / cleanup steps are told to answer DONE|FAIL
    SCRIPT: (
        (DONE, PASS_WITH_MANUAL, FAIL, BLOCKED, SKIPPED),  # PASS-WITH-MANUAL: the acceptance step (script) with MANUAL items left
        FAIL,
    ),  # no model: the driver runs the command in the prompt; only the test run answers BLOCKED (cannot run: infrastructure)
    PUBLISHER: ((DONE, FAIL), FAIL),
    ARCHITECT: ((DONE, BLOCKED, LANDED, MISSING, ESCALATE), BLOCKED),  # DONE|BLOCKED planning a fix, LANDED|MISSING checking it
    SCOUT: ((DONE, BLOCKED), BLOCKED),
    **dict.fromkeys(AUDITORS, ((CLEAN, FIXES, BLOCKED), BLOCKED)),
    **dict.fromkeys(AUDITOR_ESCALATE, ((CLEAN, FIXES, BLOCKED, ESCALATE), BLOCKED)),  # first pass only: ESCALATE reruns the audit once on Opus
}


RERUN_FROM = {  # role -> the history() rule of its automatic re-run (cli_wave.recover_unreported): a review re-run keeps the dev, a script re-run keeps the whole task
    REVIEWER: {"from": "review"},
    SCRIPT: {"from": "script"},
}
SEVERE_PATTERN = r"\b(FAIL|blocker|should-fix|should fix|critical|high|medium|must|wrong|risky)\b"  # severity words of the auditor ranks (agents/sec-auditor.md) plus the FAIL marks; audit_phases compiles it (re.I)

# verdicts that count as a finished step in `wave.py status`
STEP_OK = (PASS, DONE, CLEAN, PASS_WITH_MANUAL)


REVIEW_STEP_PREFIX = "review"  # step-name prefix of a reviewer step

EMPTY_DIFF_EXEMPT_TYPES = ("report", "research")  # task Types the empty-diff check does not apply to (their deliverable is not a repo diff)

# event cause fields: a dispatch or report event carries them (event_cause.py reads them, the old why and reason text is the fallback)
EVENT_CAUSE_KEY = "cause"  # dispatch event field: the cause (one of EVENT_CAUSES)
EVENT_EXTRA_ROUND_KEY = "extra_round"  # dispatch event field: a bool, the dispatch is an extra review round
EVENT_REASON_CODE_KEY = "reason_code"  # report event field: the reason code (one of EVENT_REASON_CODES)
# step kind fields: a dispatch event carries `kind` (one of EVENT_KINDS); the kind of a step reads it first, the step id prefix is the fallback (steps_fields.step_kind)
EVENT_KIND_KEY = "kind"  # dispatch event field: the step kind (one of EVENT_KINDS)
EVENT_KNOWN_KEY = "known"  # dispatch event field: the ids of the task files present when the fix-plan round started; task files outside it are the round's own (a list of task ids)
EVENT_ANSWERS_KEY = "answers"  # dispatch event field: the report id this dispatch reacts to (a str; a late merge batch carries a list of ids); event_links.py reads it, the position reading is the fallback
KIND_FIX_PLAN = "fix-plan"  # step kind: a fix-plan architect round
KIND_AUDIT = "audit"  # step kind: an audit step (AUDIT_STEP_PREFIX)
KIND_MERGE = "merge"  # step kind: a wave merge step (MERGE_STEP_PREFIX)
KIND_OTHER = "other"  # step kind: no kind word matched
EVENT_KINDS = (KIND_FIX_PLAN, KIND_AUDIT, KIND_MERGE, KIND_OTHER)
AUDIT_STEP_PREFIX = "audit-"  # step id prefix of an audit step (audit-sec-2, audit-arch-opus)
# task file header: a fix task carries `Origin: fix-plan` (fix_task_ids reads it)
ORIGIN_HEADER = "Origin"  # task file header name
ORIGIN_FIX_PLAN = "fix-plan"  # Origin header value of a task a fix plan wrote
CAUSE_E1A, CAUSE_E1B, CAUSE_E1C, CAUSE_E1D = "e1a", "e1b", "e1c", "e1d"  # E1 escalations, by letter (E1_WHY)
CAUSE_ROUTE = "route"  # a logged route: the `route:` prefix or an E1 letter in the why
CAUSE_TEST_RUN = "test_run"  # red test run step
CAUSE_QUALITY_RUN = "quality_run"  # red quality run step
CAUSE_TASK_GATES = "task_gates"  # red task gates step
CAUSE_ENV_REPAIR_TEST = "env_repair_test"  # environment repair before a test run
CAUSE_ENV_REPAIR_GATES = "env_repair_gates"  # environment repair before task gates
CAUSE_ESCALATION_GATE = "escalation_gate"  # escalation gate step
CAUSE_PREFLIGHT = "preflight"  # report preflight step
CAUSE_PREREVIEW = "prereview"  # local pre-review step
CAUSE_JOB_CHECK = "job_check"  # job check step
CAUSE_SCOPE = "scope"  # scope list step
CAUSE_DOCFIX = "docfix"  # docs-only fix step
CAUSE_VERIFY = "verify"  # blocked dev checks step
CAUSE_RESEARCH_APPLY = "research_apply"  # research apply step
CAUSE_EMPTY_DIFF = "empty_diff"  # review check: empty job diff (review_checks --check empty)
CAUSE_RELATED_TESTS = "related_tests"  # review check: red related tests (review_checks --check tests)
CAUSE_OTHER = "other"  # no cause word matched
EVENT_CAUSES = (
    CAUSE_E1A,
    CAUSE_E1B,
    CAUSE_E1C,
    CAUSE_E1D,
    CAUSE_ROUTE,
    CAUSE_TEST_RUN,
    CAUSE_QUALITY_RUN,
    CAUSE_TASK_GATES,
    CAUSE_ENV_REPAIR_TEST,
    CAUSE_ENV_REPAIR_GATES,
    CAUSE_ESCALATION_GATE,
    CAUSE_PREFLIGHT,
    CAUSE_PREREVIEW,
    CAUSE_JOB_CHECK,
    CAUSE_SCOPE,
    CAUSE_DOCFIX,
    CAUSE_VERIFY,
    CAUSE_RESEARCH_APPLY,
    CAUSE_EMPTY_DIFF,
    CAUSE_RELATED_TESTS,
    CAUSE_OTHER,
)
CODE_NO_VERDICT, CODE_NO_REPORT, CODE_STUB, CODE_CHECK_ERROR, CODE_KILLED, CODE_OTHER = (
    "no_verdict",
    "no_report",
    "stub",
    "check_error",
    "killed",
    "other",
)  # reason codes of a report event: the unclear reasons of the auto retry, a killed run, and other
EVENT_REASON_CODES = (CODE_NO_VERDICT, CODE_NO_REPORT, CODE_STUB, CODE_CHECK_ERROR, CODE_KILLED, CODE_OTHER)

NEED_MAX = 200  # the longest merger NEED text kept (verdicts merger reason, report_marks text mark)
# verdict strictness: a higher rank is stricter; a block can only raise the rank of a report's verdict
VERDICT_STRICTNESS = {
    PASS: 0,
    DONE: 0,
    CLEAN: 0,
    PASS_WITH_MANUAL: 0,
    LANDED: 1,
    SKIPPED: 2,
    FIXES: 3,
    FAIL: 4,
    MISSING: 5,
    ESCALATE: 6,
    BLOCKED: 7,
}
SUCCESS_VERDICTS = (PASS, DONE, CLEAN, PASS_WITH_MANUAL)  # a block may not claim these over a report's verdict: it becomes the role's safe verdict
