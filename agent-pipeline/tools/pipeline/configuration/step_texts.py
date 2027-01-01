"""Fixed texts the driver writes or matches: the feature lock name, the WIP commit subject, the skip and
note texts, report headings, retry hints, the `why` texts of script and dispatch reasons, and the check texts."""

import re

LOCAL_MODEL_DOWN_MARKER = "local model down"  # report text that marks a step whose local model was down: plan_context digest lines, the escalation gate's skip line, steps_gate.gate_veto's Haiku-fallback trigger

NO_DIFF_NOTE = "job-diff checks skipped: the job diff is unavailable"  # the skip note of every job-diff check when the diff cannot be read

NO_TEST_NOTE = "test run skipped: the task has no Test line"  # the note of a task with no Test line: nothing ran

NO_COMMIT_NOTE = "FAIL: the dev reported DONE but its job branch has no commit (job worktree {root}): commit the work in the job worktree, then report DONE again"  # the FAIL of a DONE dev whose brief predicts code and whose job holds no commit; {root} is the job worktree root

NOT_GREEN_SKIP_NOTES = (NO_TEST_NOTE, NO_DIFF_NOTE)  # skip notes that mean no green check: a task with no Test line, an unreadable job diff

FEATURE_LOCK = "feature.lock"  # inside the feature's WORK_DIR folder: one `wave.py feature` per feature: two of them would plan the same phase and write the same TASKS.md/Plan.md

UNREPORTED_RERUN_NOTE = "the driver stopped while this was running: one automatic re-run"  # canned note of the automatic re-run of a dispatch that ended with no report (cli_wave.recover_unreported)
# canned note for a logged dispatch that a re-exec never started (cli_wave_recover.release_unstarted)
UNSTARTED_RERUN_NOTE = "the driver restarted on new tools before this step started: it runs again"

REAUDIT_OLDER_HEADING = (
    "## Older tracked files (not blocking)"  # re-audit report section: findings in files the fix commits did not touch; never blocks (audit_phases.older_split)
)

# reviewer FAIL with no finding line: unclear, the auto retry runs the reviewer once more (verdicts.verdict, cli_orch _auto_retry)
STUB_REASON = "reviewer FAIL without findings"

# reviewer FAIL whose only finding is a CHECK-ERROR line (the harness check did not run, counts 0): unclear, the auto retry reruns the reviewer; a second one asks the lead
CHECK_ERROR_REASON = "reviewer FAIL with only a CHECK-ERROR: the harness check did not run"

NO_REPORT_REASON = "no report file written"  # the reason of a run that wrote no report file (the auto retry runs for it)

NO_TURN_REASON = "no model turn ran"  # the reason of a session that ended before the model answered once: nothing was tried (the auto retry runs for it)
NO_TURN_REPORT = "NOT RUN: no model turn ran in this session ({why})\n"  # the report the driver writes for it; {why}: how the session ended
NO_TURN_MARK = "NOT RUN:"  # the first words of that report

WIP_SUBJECT = "wip(dev): {task} session cut with no report, work in progress"  # subject of the WIP commit the driver makes of a dev dispatch that ended with no report (cli_orch_verdicts.wip_commit)
DOCS_LEFT_SUBJECT = (
    "docs: edits that docs step {step} left uncommitted"  # subject of the commit the driver makes of a docs-writer session's leftover edits (docs_commit.py)
)

DEV_COMMITS_NOTE = "; the job branch already holds these commits, do only what is left of the brief: {commits}"  # appended to the no-report retry note of a dev whose job branch has commits

# BLOCKED retry hint (cli_wave._ask_text): an agent step's retry carries a note; a merge or script step takes none
RETRY_NOTE_FLAG = ' --note "edit <path>:<line> to the replacement text"'  # appended to the suggested `orch.py retry --step <step>`

RETRY_NOTE_RULE = "note: --note names a repo path (edit <path>:<line> ...), or --field F --value V pairs edit a task-file line (as cs-plan edit-task); verdict words: {verdicts}"  # {verdicts}: the role's allowed verdicts

NON_AGENT_STEP_PREFIXES = ("merge", "script")  # step-name prefixes the driver runs without an agent: no note

EXTRA_ROUND_BRIEF = """The review of this task failed in every round so far. You are the last session before the run stops and the lead is asked.
Read the task, each review below and the diff. Then, for each finding of the last review, do one of two things:
- The finding is right: fix it in the job worktree and commit.
- The finding is wrong: leave the code as it is and write in your report the line `DISPUTED: <finding id>: <why it is wrong, with file:line>`.
Report DONE in both cases, also when you dispute every finding and made no commit: the reviewer reads your reasons and judges once more.
"""  # head of the rework file of the extra review round (steps_review._extra_round)
EXTRA_ROUND_FAILED = ", and the extra round after them failed too"  # in the ask for the lead: the stronger session had its try
DISPUTE_NOTE = (  # added to the brief of the reviewer that judges the extra review round; {reviews}: its rework file, {report}: its report
    "\nThe dev round before this review had to answer every review in {reviews}; its report is {report}. It may call a finding wrong on a `DISPUTED:` line, "
    "also without a new commit: check each such claim yourself. Without proof of your own the finding stays open and the verdict is FAIL."
)
ALLOWED_NO_COMMIT_NOTE = (  # for the one more review of a task that may end without a commit; {review}: the failed one, {report}: the dev's answer
    "\nThis task may end without a commit (`No-change: allowed`), and the dev made none after the review {review}: its answer is in {report}. Do not ask "
    "for a commit as such. Check the answer yourself: when the Done lines hold on the code as it is, the finding was wrong and the verdict is PASS. "
    "Otherwise the finding stays open and the verdict is FAIL."
)

PLAN_FIXED_NOTE = (  # added to the brief of the dev that runs after the plan fix of a fault it reported
    "\nAn earlier run stopped on a fault of the plan ({report}). The task file is corrected since: work from the task file as it is now. "
    "Work that is already on the job branch stays."
)

# `why` texts of the script and dispatch reasons (the log reads them as prefixes; text is fixed, the readers match it)
E1_WHY = {
    "a": "E1(a): dev gate stayed red after the Haiku tries; Sonnet dev",
    "b": "E1(b): dev escalated; Sonnet dev",
    "c": "E1(c): reviewer escalated; Sonnet reviewer",
    "d": "E1(d): fix-gate fix failed (BLOCKED or red re-merge); Sonnet fix",
}  # e1.model_for: the why of an E1 escalation, by letter

TOP_RUNG_WHY = "E1(a): dev checks stayed red after the Sonnet dev too; Opus dev"  # steps_red: the why of the one dev run on DEV_TOP_MODEL

E1_LETTER_RE = re.compile(r"E1\([a-d]\)")  # routing_log: a Sonnet dispatch's why that names its E1 letter

ROUTE_PREFIX = "route:"  # routing_log: the why prefix of a logged route

UNLOGGED_WHY = "route: unlogged: Sonnet dispatch with no E1(x) letter"  # the why _disp writes when a Sonnet route is unlogged

PREFLIGHT_WHY = "report preflight: the dev report checked against the task's Done line by script; FAIL goes back to the dev"  # report_preflight: the why of the preflight step

DOCFIX_WHY = "docfix: repeated docs-only one-line finding applied by script, then the reviewer runs again"  # steps_docfix: the why of the docs fix

ENV_REPAIR_WHY = "environment repair (worktree_setup rerun in the job worktree)"  # steps_env: `why` prefix of the repair dispatch

PLAN_FIX_CHECK_WHY = (
    "check of the corrected task file: its plan checks and its Test lines, once; a problem goes to the lead"  # plan_fix_check: the why of the step
)

VERIFY_WHY = "blocked dev checks: Test lines and gates in the job worktree; green goes to review, red asks the lead"  # steps_verify: the why of the check step

TEST_RUN_WHY = "test run"  # steps_env: the red step kind of a test run that runs again after the repair

TASK_GATES_WHY = "task gates"  # steps_env: the red step kind of task gates that runs again after the repair

QUALITY_RUN_WHY = "quality run"  # the red step kind of a quality run

ESCALATION_GATE_WHY = "escalation gate"  # the why of the escalation gate step


RESEARCH_APPLY_WHY = "research apply"  # the why of the research apply step

EMPTY_DIFF_WHY = (
    "review check: the job branch has no commit over its job base; FAIL goes back to the dev as a free round, no reviewer"  # review_checks --check empty
)

RELATED_TESTS_WHY = "review check: related tests (affected by the changed files) red in the job worktree, run by script; FAIL goes back to the dev"  # review_checks --check tests

RELATED_TESTS_OFF_LINE = (  # stderr line when the related-tests check has no runner
    "related-tests check off: pipeline.json has no `test_files`, so no related test runs; the check passes"
)


NO_VERDICT_REASON = "no clear verdict"  # the reason of a report with no `VERDICT:` line that the role's safe verdict answers

SCRIPT_CRASH_REASON = "script step crashed"  # the reason prefix of a script step that ended in an error with no VERDICT line: a pipeline fault, never the dev's

EXAM_UNPROVEN_REASON = "examination missing, malformed or without proof"  # the reason of an examiner report no script can take a verdict from
UNPROVEN_NOTE = (  # the retry prompt of such a report
    "the previous report gave no proof a script can read: it needs the examination key in the shape the brief gives; "
    "a FIXES, `partly met` or `not met` needs a high or medium finding you ran, inside the entry and new, a scenario that cannot run here is listed "
    "under `unchecked`, and a pairs report names each pair it ran"
)

UNANSWERED_REASON = "reviewer PASS with an earlier finding left open"  # the reason of a review that passes and does not answer a finding its brief listed

UNCLEAR_REASONS = (
    NO_VERDICT_REASON,
    NO_REPORT_REASON,
    NO_TURN_REASON,
    STUB_REASON,
    CHECK_ERROR_REASON,
    EXAM_UNPROVEN_REASON,
    UNANSWERED_REASON,
)  # the dev reasons the auto retry (cli_orch _auto_retry) has already run for

KILLED_RC = "rc=-"  # a claude run ended by a signal (`wave: claude rc=-9`): as unclear as a missing verdict, retried the same way
MISSING_HARNESS_PHRASES = (  # lowercase whole phrases of a dev ESCALATE reason that name a missing harness or fixture: one Haiku retry, then a plan gap for the lead (triggers.missing_harness_escalate, read by e1.is_missing_harness and steps._after_dev_other); no Sonnet. Only "missing"/"is missing" forms: "no harness changes needed" is not a gap
    "missing harness",
    "harness is missing",
    "missing fixture",
    "fixture is missing",
)
REVIEW_STEP_PREFIX = "review"  # step-name prefix of a reviewer step
AUDIT_STEP_PREFIX = "audit-"  # step id prefix of an audit step (audit-sec-2, audit-arch-opus)
EMPTY_DIFF_EXEMPT_TYPES = ("report", "research")  # task Types the empty-diff check does not apply to (their deliverable is not a repo diff)
# task file header: a fix task carries `Origin: fix-plan` (fix_task_ids reads it)
ORIGIN_HEADER = "Origin"  # task file header name
ORIGIN_FIX_PLAN = "fix-plan"  # Origin header value of a task a fix plan wrote
