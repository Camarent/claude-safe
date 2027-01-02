"""Event cause, step kind and reason code words: the fields a dispatch or report event carries and the values they take.
verdicts.py re-exports them; event_cause.py and steps_fields.py read them."""

# event cause fields: a dispatch or report event carries them (event_cause.py reads them, the old why and reason text is the fallback)
EVENT_CAUSE_KEY = "cause"  # dispatch event field: the cause (one of EVENT_CAUSES)
EVENT_EXTRA_ROUND_KEY = "extra_round"  # dispatch event field: a bool, the dispatch is an extra review round
EVENT_REASON_CODE_KEY = "reason_code"  # report event field: the reason code (one of EVENT_REASON_CODES)
# step kind fields: a dispatch event carries `kind` (one of EVENT_KINDS); the kind of a step reads it first, the step id prefix is the fallback (steps_fields.step_kind)
EVENT_KIND_KEY = "kind"  # dispatch event field: the step kind (one of EVENT_KINDS)
EVENT_KNOWN_KEY = "known"  # dispatch event field: the ids of the task files present when the fix-plan round started; task files outside it are the round's own (a list of task ids)
EVENT_TASK_FILES_KEY = "task_files"  # field of an architect dispatch on one task: {task id: digest} of every task file before the round
EVENT_EDGE_REASONS_KEY = (
    "edge_reasons_asked"  # metrics.jsonl `plan-ask` line of a stage folder: true when the planner of its plan was asked for a reason per depends edge
)
# dispatch event field of a fix plan, a re-audit and a later review round: the open findings its brief told it to answer (open_findings rows)
EVENT_ASKED_KEY = "findings_asked"
# dispatch event field of a fix plan: true when its brief said that a task may only answer one of those findings (fix_cover.held_to_findings)
EVENT_FINDINGS_ONLY_KEY = "findings_only"
# dispatch event field of a review that reads only a change: the job heads (worktrees.job_heads) the review before saw
EVENT_SINCE_KEY = "review_since"
# report event field of such a review: how many of its new blocking findings are in code that did not change since
EVENT_LATE_KEY = "late_findings"
EVENT_OPEN_KEY = "open_findings"  # report event field of an audit that says FIXES: the findings it leaves open (open_findings rows)
EVENT_DROPPED_KEY = "findings_dropped"  # report event field of a fix plan: the findings it leaves out as wrong, each {"id", "reason"}
PLAN_CHECK_RETRY = "plan_check"  # key of a retry event that carries the start-check problems of a fix plan
EVENT_ANSWERS_KEY = "answers"  # dispatch event field: the report id this dispatch reacts to (a str; a merge batch carries a list of ids); event_links.py reads it, the position reading is the fallback
KIND_FIX_PLAN = "fix-plan"  # step kind: a fix-plan architect round
FIRST_FIX_PLAN = f"{KIND_FIX_PLAN}-1"  # step id of the fix plan of the first audit pass: it answers the audits and the examiners and gets the nits to fix
KIND_AUDIT = "audit"  # step kind: an audit step (AUDIT_STEP_PREFIX)
KIND_MERGE = "merge"  # step kind: a batch merge step (MERGE_BATCH_STEP_PREFIX)
KIND_OTHER = "other"  # step kind: no kind word matched
EVENT_KINDS = (KIND_FIX_PLAN, KIND_AUDIT, KIND_MERGE, KIND_OTHER)
CAUSE_E1A, CAUSE_E1B, CAUSE_E1C, CAUSE_E1D = "e1a", "e1b", "e1c", "e1d"  # E1 escalations, by letter (E1_WHY)
CAUSE_ROUTE = "route"  # a logged route: the `route:` prefix or an E1 letter in the why
CAUSE_TEST_RUN = "test_run"  # red test run step
CAUSE_QUALITY_RUN = "quality_run"  # red quality run step
CAUSE_TASK_GATES = "task_gates"  # red task gates step
CAUSE_ENV_REPAIR_TEST = "env_repair_test"  # environment repair before a test run
CAUSE_ENV_REPAIR_GATES = "env_repair_gates"  # environment repair before task gates
CAUSE_ESCALATION_GATE = "escalation_gate"  # escalation gate step
CAUSE_PREFLIGHT = "preflight"  # report preflight step
CAUSE_SCOPE = "scope"  # scope list step
CAUSE_DOCFIX = "docfix"  # docs-only fix step
CAUSE_PLAN_FIX_CHECK = "plan_fix_check"  # check of a task file the architect corrected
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
    CAUSE_SCOPE,
    CAUSE_DOCFIX,
    CAUSE_PLAN_FIX_CHECK,
    CAUSE_VERIFY,
    CAUSE_RESEARCH_APPLY,
    CAUSE_EMPTY_DIFF,
    CAUSE_RELATED_TESTS,
    CAUSE_OTHER,
)
CODE_NO_VERDICT, CODE_NO_REPORT, CODE_NO_TURN, CODE_STUB, CODE_CHECK_ERROR, CODE_UNPROVEN, CODE_UNANSWERED, CODE_KILLED, CODE_OTHER = (
    "no_verdict",
    "no_report",
    "no_turn",
    "stub",
    "check_error",
    "unproven",
    "unanswered",
    "killed",
    "other",
)  # reason codes of a report event: the unclear reasons of the auto retry, a killed run, and other
EVENT_REASON_CODES = (CODE_NO_VERDICT, CODE_NO_REPORT, CODE_NO_TURN, CODE_STUB, CODE_CHECK_ERROR, CODE_UNPROVEN, CODE_UNANSWERED, CODE_KILLED, CODE_OTHER)

RED_CHECK_NAMES = {CAUSE_TEST_RUN: "Test lines", CAUSE_TASK_GATES: "task gates"}  # a red script step -> its name in a dev brief and in a stop
