"""Verdict words, verdict word tables, role names, the role table (allowed verdicts) and the auditor names. No other configuration name lives or is re-exported
here."""

from .models import AUDITOR_ESCALATE

# verdict words (first line of a report: `VERDICT: X`)
# PASS_WITH_MANUAL (acceptance step: every automatic check passed, only `eyes:` (MANUAL) items remain for the human reviewer; the driver counts it as passed) is in the tuple: bandit B105 flags a string assigned to a name that contains PASS
PASS, FAIL, DONE, ESCALATE, BLOCKED, PASS_WITH_MANUAL = "PASS", "FAIL", "DONE", "ESCALATE", "BLOCKED", "PASS-WITH-MANUAL"
NEED = "NEED"  # merger status line `NEED: <what>`: a denied commit or missing brief item; the verdict is BLOCKED, the stage is flagged
CLEAN, FIXES = "CLEAN", "FIXES"  # auditors
NOT_CHECKED = "NOT-CHECKED"  # an examiner found no fault but could not run every scenario: the step is finished and the lead is shown what was not checked
LANDED, MISSING = "LANDED", "MISSING"  # architect checking a fix
PLAN_ERROR = "PLAN-ERROR"  # reviewer report line `PLAN-ERROR: <what to fix in which task file>`: the task file (a Done-line symbol or path) is wrong, not the dev; the architect fixes it, no dev retry
SPEC_CONFLICT = "SPEC-CONFLICT"  # reviewer report line `SPEC-CONFLICT: <Done line text and the plan or code path it contradicts>`: the lead amends the task file (ask_main), no dev round, no failed round
SKIPPED = "SKIPPED"  # script step that did not do its work (a tool it needs is down): never a pass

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
UX_REVIEWER = "ux-reviewer"
FRESHNESS_AUDITOR = "freshness-auditor"  # docs freshness audit: one Haiku pass per feature at its finish phase (no escalation)
EXAMINER = "examiner"  # proves one backlog entry by running code (examiner.py)
AUDITORS = ("sec-auditor", "arch-auditor", UX_REVIEWER, FRESHNESS_AUDITOR, EXAMINER)
# read-only agents: their Write tool reaches the input file of their own report and nothing else (report_guard.py)
REPORT_ONLY_AGENTS = (TESTER, WEB_TESTER, MERGER, SCOUT, *(agent for agent in AUDITORS if agent != UX_REVIEWER))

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
    EXAMINER: ((CLEAN, FIXES, BLOCKED, DONE), BLOCKED),  # DONE: a session that holds several looks; each look has a verdict of its own (exam_blocks.py)
}

RERUN_FROM = {  # role -> the history() rule of its automatic re-run (cli_wave.recover_unreported): a review re-run keeps the dev, a script re-run keeps the whole task
    REVIEWER: {"from": "review"},
    SCRIPT: {"from": "script"},
}

# verdicts that count as a finished step in `wave.py status`
STEP_OK = (PASS, DONE, CLEAN, PASS_WITH_MANUAL, NOT_CHECKED)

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
