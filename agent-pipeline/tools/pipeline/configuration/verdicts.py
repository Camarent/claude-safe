"""Verdict words, role names, the role table (allowed verdicts), auditors and merge marks."""

import re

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
LOCAL_MODEL_DOWN_MARKER = "local model down"  # report text that marks a step whose local model was down: plan_context digest lines, the escalation gate's skip line, steps_gate._gate_veto's Haiku-fallback trigger
NO_DIFF_NOTE = "job-diff checks skipped: the job diff is unavailable"  # the skip note of every job-diff check when the diff cannot be read
NO_TEST_NOTE = "test run skipped: the task has no Test line"  # the note of a task with no Test line: nothing ran
NO_COMMIT_NOTE = "FAIL: the dev reported DONE but its job branch has no commit (job worktree {root}): commit the work in the job worktree, then report DONE again"  # the FAIL of a DONE dev whose brief predicts code and whose job holds no commit; {root} is the job worktree root
NOT_GREEN_SKIP_NOTES = (NO_TEST_NOTE, NO_DIFF_NOTE)  # skip notes that mean no green check: a task with no Test line, an unreadable job diff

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

MERGE_CONFLICT_MARK = (
    "merge conflict"  # merge_wave.py report text for a git conflict; with pipeline.json `merge_fix_conflict_only` only a report holding it gets a merger
)
MERGE_FIX_TRIES = 2  # pipeline.json `merge_fix_tries`: automatic merger rounds after a merge FAIL before the lead is asked (0 = ask at once, 1 = one round)
MERGE_RED_MARK = (
    "tests are red after the merge"  # merge_wave.py report line for a red gate (not a conflict): graph.py dispatches a fix-gate dev, not the merger
)
GATE_NOT_START_RC = 127  # final_check result rc of a gate that did not start (shell "cannot run" code): with GATE_NOT_START_MARK at the start of its text
GATE_NOT_START_MARK = "gate could not start"  # final_check result text of a gate whose pipeline script is missing or cannot be spawned: an infrastructure block, never "tests are red" (merge_wave._gate_step)
WAVE_KEY_PREFIX = "w"  # merge key of wave N: w<N>; its ladder ids are merge-w<N>, fix-gate-w<N> (the old ids)
BATCH_KEY_PREFIX = "b"  # merge key of a late batch: b<k>, k = 1 + the highest batch number in the log (graph_merge_steps.next_batch_key)
MERGE_STEP_PREFIX = (
    "merge-w"  # wave merge step id: merge-w<N>, the first step of the wave's merge ladder (the ladder of merge key w<N>; batch keys b<k> give merge-b<k>)
)
FIX_GATE_STEP_PREFIX = "fix-gate-w"  # fix-gate dev step id: fix-gate-w<N>[<tag>], the fix of a red merge gate of wave N
MERGE_KEY_STEP_PREFIX = "merge-"  # prefix of a merge ladder step id under any merge key: merge-<key>[<tag>], key w<N> (wave) or b<k> (late batch)
FIX_GATE_KEY_STEP_PREFIX = "fix-gate-"  # prefix of a fix-gate step id under any merge key: fix-gate-<key>[<tag>]
MERGE_BATCH_STEP_PREFIX = MERGE_KEY_STEP_PREFIX + BATCH_KEY_PREFIX  # merge step id of a batch key: merge-b<k>, the first step of the batch's ladder
FIX_GATE_BATCH_STEP_PREFIX = FIX_GATE_KEY_STEP_PREFIX + BATCH_KEY_PREFIX  # fix-gate step id of a batch key: fix-gate-b<k>[<tag>]
MERGE_REPEAT_SUFFIX = r"(?:-\d+|-g\d+)*"  # repeat merge ids after the first step: -<k> (merger re-merge) or -g<k> (fix-gate dev), any number, repeated; -p<k> and -late<k> never match
CLOSE_WHY_REPAIR = "repair"  # why of the report event that merge_wave --close-wave records after a committed repair
CLOSE_ID_PREFIX = "close-"  # id prefix of that report event: close-merge-w<N>-<k>

FEATURE_LOCK = "feature.lock"  # inside the feature's WORK_DIR folder: one `wave.py feature` per feature: two of them would plan the same phase and write the same TASKS.md/Plan.md
RERUN_FROM = {  # role -> the history() rule of its automatic re-run (cli_wave.recover_unreported): a review re-run keeps the dev, a script re-run keeps the whole task
    REVIEWER: {"from": "review"},
    SCRIPT: {"from": "script"},
}
UNREPORTED_RERUN_NOTE = "the driver stopped while this was running: one automatic re-run"  # canned note of the automatic re-run of a dispatch that ended with no report (cli_wave.recover_unreported)
REAUDIT_OLDER_HEADING = (
    "## Older tracked files (not blocking)"  # re-audit report section: findings in files the fix commits did not touch; never blocks (audit_phases.older_split)
)
SEVERE_PATTERN = r"\b(FAIL|blocker|should-fix|should fix|critical|high|medium|must|wrong|risky)\b"  # severity words of the auditor ranks (agents/sec-auditor.md) plus the FAIL marks; audit_phases compiles it (re.I)

# verdicts that count as a finished step in `wave.py status`
STEP_OK = (PASS, DONE, CLEAN, PASS_WITH_MANUAL)

# reviewer FAIL with no finding line: unclear, the auto retry runs the reviewer once more (verdicts.verdict, cli_orch _auto_retry)
STUB_REASON = "reviewer FAIL without findings"
# reviewer FAIL whose only finding is a CHECK-ERROR line (the harness check did not run, counts 0): unclear, the auto retry reruns the reviewer; a second one asks the lead
CHECK_ERROR_REASON = "reviewer FAIL with only a CHECK-ERROR: the harness check did not run"
NO_REPORT_REASON = "no report file written"  # the reason of a run that wrote no report file (the auto retry runs for it)
WIP_SUBJECT = "wip(dev): {task} session cut with no report, work in progress"  # subject of the WIP commit the driver makes of a dev dispatch that ended with no report (cli_orch_verdicts.wip_commit)
DEV_COMMITS_NOTE = "; the job branch already holds these commits, do only what is left of the brief: {commits}"  # appended to the no-report retry note of a dev whose job branch has commits
FINDING_SKIP_PATTERN = r"^\W*(?:VERDICT\s*:|REPORT\s+a\d+|wrong\W*\d+)"  # lines that are no finding: the VERDICT line, the counts line `wrong N, risky N, nit N`, the `REPORT aNN` line; verdicts.py compiles it (re.I)


# BLOCKED retry hint (cli_wave._ask_text): an agent step's retry carries a note; a merge or script step takes none
RETRY_NOTE_FLAG = ' --note "edit <path>:<line> to the replacement text"'  # appended to the suggested `orch.py retry --step <step>`
RETRY_NOTE_RULE = "note: --note names a repo path (edit <path>:<line> ...), or --field F --value V pairs edit a task-file line (as cs-plan edit-task); verdict words: {verdicts}"  # {verdicts}: the role's allowed verdicts
NON_AGENT_STEP_PREFIXES = ("merge", "script")  # step-name prefixes the driver runs without an agent: no note
REVIEW_STEP_PREFIX = "review"  # step-name prefix of a reviewer step

# `why` texts of the script and dispatch reasons (the log reads them as prefixes; text is fixed, the readers match it)
E1_WHY = {
    "a": "E1(a): dev gate stayed red after the Haiku tries; Sonnet dev",
    "b": "E1(b): dev escalated; Sonnet dev",
    "c": "E1(c): reviewer escalated; Sonnet reviewer",
    "d": "E1(d): fix-gate fix failed (BLOCKED or red re-merge); Sonnet fix",
}  # e1.model_for: the why of an E1 escalation, by letter
E1_LETTER_RE = re.compile(r"E1\([a-d]\)")  # routing_log: a Sonnet dispatch's why that names its E1 letter
ROUTE_PREFIX = "route:"  # routing_log: the why prefix of a logged route
UNLOGGED_WHY = "route: unlogged: Sonnet dispatch with no E1(x) letter"  # the why _disp writes when a Sonnet route is unlogged
PREFLIGHT_WHY = "report preflight: the dev report checked against the task's Done line by script; FAIL goes back to the dev"  # report_preflight: the why of the preflight step
DOCFIX_WHY = "docfix: repeated docs-only one-line finding applied by script, then the reviewer runs again"  # steps_docfix: the why of the docs fix
ENV_REPAIR_WHY = "environment repair (worktree_setup rerun in the job worktree)"  # steps_env: `why` prefix of the repair dispatch
VERIFY_WHY = (
    "blocked dev checks: Test lines and gates in the job worktree; green goes to review, red goes back to the dev"  # steps_verify: the why of the check step
)
TEST_RUN_WHY = "test run"  # steps_env: the red step kind of a test run that runs again after the repair
TASK_GATES_WHY = "task gates"  # steps_env: the red step kind of task gates that runs again after the repair
QUALITY_RUN_WHY = "quality run"  # the red step kind of a quality run
ESCALATION_GATE_WHY = "escalation gate"  # the why of the escalation gate step
PREREVIEW_WHY = "local pre-review"  # the why of the local pre-review step
RESEARCH_APPLY_WHY = "research apply"  # the why of the research apply step
EMPTY_DIFF_WHY = (
    "review check: the job branch has no commit over its job base; FAIL goes back to the dev as a free round, no reviewer"  # review_checks --check empty
)
RELATED_TESTS_WHY = "review check: related tests (affected by the changed files) red on the job and green on the job base, run by script; FAIL goes back to the dev"  # review_checks --check tests
EMPTY_DIFF_EXEMPT_TYPES = ("report", "research")  # task Types the empty-diff check does not apply to (their deliverable is not a repo diff)
RELATED_TESTS_OFF_LINE = (  # stderr line when the related-tests check has no runner
    "related-tests check off: pipeline.json sets no affected_test_cmd, so no related test runs; the check passes"
)
REVIEW_CHECK_TMP_PREFIX = "review-check-base-"  # prefix of the temp folder the related-tests check puts its job base worktree in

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
NO_VERDICT_REASON = "no clear verdict"  # the reason of a report with no `VERDICT:` line that the role's safe verdict answers
UNCLEAR_REASONS = (
    NO_VERDICT_REASON,
    NO_REPORT_REASON,
    STUB_REASON,
    CHECK_ERROR_REASON,
)  # the dev reasons the auto retry (cli_orch _auto_retry) has already run for
KILLED_RC = "rc=-"  # a claude run ended by a signal (`wave: claude rc=-9`): as unclear as a missing verdict, retried the same way

# status block: one fenced JSON object in a report (report_marks.py reads it, verdicts.status_block parses it)
STATUS_FENCE = "json status"  # info string of the fence: a line ```json status opens it, a line ``` closes it
EVENT_MARKS_KEY = "marks"  # report event field: the marks of the report (report_marks.record_marks)
STATUS_BLOCK_ASK = (  # the text the briefs and agent files ask for (task-6 wires it in)
    "end the report with one fenced block: a line ```json status, then one JSON object with the key verdict "
    "(the same word as the VERDICT line) and the keys of the marks you found, then a line ```; "
    "the VERDICT line stays the first line. "
    'Mark keys and shapes: counts {"wrong": int, "risky": int, "nit": int}; plan_error str; '
    'spec_conflict str; plan_gap {"cause": str, "text": str}; no_fix str; exact_fix bool; need str; '
    'check_error bool; nit_only bool; gates_line bool; escalate_reason str; gate {"kind": str, "why": str}; '
    "local_down bool; gap_tasks int; retro [[kind, text]]; diff_sha str; "
    'findings [{"severity": "wrong" | "risky" | "inherited" | "nit", "file": str, "line": int, "text": str}], one object per finding, '
    'with "area": "security" added when it is a security class; the counts then come from this list (inherited counts in none). '
    "Leave out a mark you did not find."
)
# mark names: the keys of a report's marks (report event field EVENT_MARKS_KEY) and of its status block
MARK_VERDICT = "verdict"  # status block only: the verdict word, one of VERDICT_STRICTNESS
MARK_COUNTS = "counts"  # {"wrong": int, "risky": int, "nit": int}: the reviewer counts line
MARK_PLAN_ERROR = "plan_error"  # str: the PLAN-ERROR line text
MARK_SPEC_CONFLICT = "spec_conflict"  # str: the SPEC-CONFLICT line text
MARK_PLAN_GAP = "plan_gap"  # {"cause": str, "text": str}: the ESCALATE PLAN GAP line
MARK_NO_FIX = "no_fix"  # str: the NO FIX line reason
MARK_EXACT_FIX = "exact_fix"  # bool: an EXACT-FIX line
MARK_NEED = "need"  # str: the merger NEED line text
NEED_MAX = 200  # the longest merger NEED text kept (verdicts merger reason, report_marks text mark)
MARK_CHECK_ERROR = "check_error"  # bool: a CHECK-ERROR line
MARK_DIFF_SHA = "diff_sha"  # str: the diff-sha of a pre-review FAIL
MARK_NIT_ONLY = "nit_only"  # bool: counts with nits only
MARK_GATES_LINE = "gates_line"  # bool: a Gates: line
MARK_ESCALATE_REASON = "escalate_reason"  # str: the ESCALATE reason ("" when none)
MARK_GATE = "gate"  # {"kind": str, "why": str}: the judge FAIL line
MARK_LOCAL_DOWN = "local_down"  # bool: the local model down marker
FINDINGS_KEY = "findings"  # status block only: the list of findings (findings.py); the counts of the block derive from it
SEVERITY_WRONG = "wrong"  # a finding: a defect the diff must fix (a FAIL)
SEVERITY_RISKY = "risky"  # a finding: the diff introduces a risk (a FAIL)
SEVERITY_INHERITED = "inherited"  # a finding the base already had: no count, never blocks a PASS
SEVERITY_NIT = "nit"  # a finding: optional, counted as nit, never blocks a PASS
SEVERITIES = (SEVERITY_WRONG, SEVERITY_RISKY, SEVERITY_INHERITED, SEVERITY_NIT)  # the severity words of a finding
FINDING_AREA_SECURITY = "security"  # the optional area of a finding in a security class
CONFIRMATION_TEXT_RE = re.compile(
    r"(?:C\d+:)?\s*(?:DONE|PASS|MET|OK)[^\w\s]*", re.I
)  # a finding whose whole text is a confirmation (`C3: DONE.`, `PASS`); match with fullmatch, so prose after the word keeps the finding
NO_DEFECT_TEXT_RE = re.compile(
    r"no (?:defect|issue|finding)s?(?: found)?\.?", re.I
)  # a finding whose whole text says there is no defect (`No defects found.`); match with fullmatch
MARK_FINDINGS_ERROR = "findings_error"  # str: why the status block's findings are malformed or missing under risky or nit counts ("" when they are fine)
FINDINGS_ERROR_REASON = "findings: malformed or missing list in the status block, no PASS"  # verdict reason of a malformed findings list
FINDINGS_BLOCK_REASON = "findings: a wrong or risky finding in the status block, no PASS"  # verdict reason of a PASS a wrong or risky finding blocks
FINDINGS_OVER_FAIL_REASON = "findings: only inherited and nit findings in the status block, PASS over the FAIL line"  # verdict reason of that PASS
MARK_GAP_TASKS = "gap_tasks"  # status block only: int, the GAP-TASKS count of a plan review
MARK_RETRO = "retro"  # status block only: list of [kind, text] pairs, the RETRO signals of retro-numbers.md
MARK_NITS_ANSWERS = "nits_answers"  # status block only: list of {"id", "answer": fix|drop, "reason"}, one per offered nits item (audit_intake)
ANSWER_FIX, ANSWER_DROP = "fix", "drop"  # the two answers an audit gives a nits item
NITS_MISSING_KEY = "nits_missing"  # report event field: the offered nits ids an audit left unanswered (audit_intake); absent when none
NITS_RETRY_KEY = "nits_retry"  # retry event field: the one free re-run of an audit for its missing nits answers (audit_intake)
MARK_SOURCE = "source"  # stored marks only: where the marks came from, SOURCE_BLOCK or SOURCE_TEXT
SOURCE_BLOCK = "block"  # the marks hold a status block of the report
SOURCE_TEXT = "text"  # the marks were read from the report text (no status block, or an old event)
MARK_KEYS = (
    MARK_COUNTS,
    MARK_PLAN_ERROR,
    MARK_SPEC_CONFLICT,
    MARK_PLAN_GAP,
    MARK_NO_FIX,
    MARK_EXACT_FIX,
    MARK_NEED,
    MARK_CHECK_ERROR,
    MARK_DIFF_SHA,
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
    MARK_EXACT_FIX: bool,
    MARK_NEED: str,
    MARK_CHECK_ERROR: bool,
    MARK_DIFF_SHA: str,
    MARK_NIT_ONLY: bool,
    MARK_GATES_LINE: bool,
    MARK_ESCALATE_REASON: str,
    MARK_GATE: dict,
    MARK_LOCAL_DOWN: bool,
    MARK_FINDINGS_ERROR: str,
    MARK_GAP_TASKS: int,
    MARK_RETRO: list,
    MARK_NITS_ANSWERS: list,
}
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
TASK_FAILED_REVIEWS = 2  # failed reviewer verdicts of one task, with no PASS and no FAIL last step, that make it failed (step_state.task_state_of)
