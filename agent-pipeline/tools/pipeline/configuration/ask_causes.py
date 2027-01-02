"""The cause classes of an open ask of a stopped driver, what puts an ask in a class, and the lines that name them (ask_cause.py).

The fixer exists for faults of the pipeline. An ask about the project's code gets it once, as the last resort after every escalation of its kind; one
about a decision never (last_resort.py)."""

from .event_causes import CAUSE_QUALITY_RUN, CAUSE_RELATED_TESTS, CAUSE_TASK_GATES, CAUSE_TEST_RUN, CAUSE_VERIFY, KIND_AUDIT, KIND_FIX_PLAN
from .flags import FINAL_TEST_STEP, FIX_WEB_STEP, TEST_LINES_STEP, WEBTEST_STEP
from .limits import ACCEPTANCE_STEP
from .merge_steps import BATCH_KEY_PREFIX, FIX_GATE_KEY_STEP_PREFIX, MERGE_KEY_STEP_PREFIX
from .models import MODEL_HAIKU, MODEL_SONNET
from .pr_gates import ALERTS_MARK, CHECKS_RED_MARK, CI_RED_PREFIX, PR_GATES_RED_MARK
from .verdicts import AUDITORS, ESCALATE, FAIL, FIXES, MERGER, REVIEWER, TESTER, WEB_TESTER

ASK_CODE = "project code"  # a red check, a finding or a failed review: work for a dev task or the lead
ASK_DECISION = "a decision"  # the spec contradicts itself, or no try can help: only the lead or the owner can say
ASK_PIPELINE = "pipeline"  # a bad plan file, a broken state, a tool or environment fault, or nothing known

# role -> the verdicts of its report that speak about the project's code
CODE_VERDICTS = {
    **dict.fromkeys(AUDITORS, (FIXES,)),
    REVIEWER: (FAIL, ESCALATE),
    TESTER: (FAIL,),
    WEB_TESTER: (FAIL,),
    MERGER: (FAIL,),
}
# a script step says FAIL about the code when it runs the project's checks: known by the cause of its dispatch, or by the start of its step id
CODE_SCRIPT_CAUSES = (CAUSE_TEST_RUN, CAUSE_TASK_GATES, CAUSE_QUALITY_RUN, CAUSE_VERIFY, CAUSE_RELATED_TESTS)
CODE_SCRIPT_STEPS = (FINAL_TEST_STEP, TEST_LINES_STEP, ACCEPTANCE_STEP, MERGE_KEY_STEP_PREFIX, FIX_GATE_KEY_STEP_PREFIX)
# text in the report of a pull request step that says a check of the code is red: such a step is BLOCKED for every reason it has
CODE_REPORT_MARKS = (CI_RED_PREFIX, PR_GATES_RED_MARK, ALERTS_MARK, CHECKS_RED_MARK)

FIXER_REASON_CAUSE = (  # why no fixer session starts on an ask; the lead gets this line. {state}: one of the STATE_ texts
    "ask {ask}: {said}, and {state}; the lead reads {report}, settles it, then retries {ask} or skips it with a note"
)
ASK_SAID = "{verdict} of the {role} is {cause}"  # {said} of that line, from the newest report
ASK_SILENT = "its step left no report"  # the same when no report says anything
STATE_DECISION = "no try can settle it"
STATE_MISSING = "these escalations never took a turn, so no fixer runs: {rungs}"
STATE_USED = "the whole ladder and the fixer's one last try failed"
STATE_LINE = "no dev can turn its Test line green: the line names no test, or its command cannot give a known result"
SIZE_ASK_LINE = (  # the line for the lead on a plan far over `max_tasks`: a decision, so no fixer session starts; {asked}: the words of the block
    "the size of the plan is for the lead to settle, nothing is broken: {asked}; start the run again to run the whole plan, "
    "or take tasks out first (cs-plan drop-task)"
)
SIZE_LOOP_LINE = "{batch}: the plan is kept and the loop runs all of it. {line}"  # what the backlog loop sends when it settles that ask itself
NO_REPORT_FILE = "the block text"  # stands for the report path in that line when the event names none
BACKLOG_REASON_CAUSE = "the lead must act: {reason}"  # the note of a batch given up on such an ask; {reason}: the line above
BLOCKED_NOTICE_CAUSE = "Blocked, for the lead session: {reasons}"  # the last line of the blocked message when no question is open for the owner

CASE_PIPELINE = "pipeline_fault"  # case of a fixer session, in its metrics row: a fault of the pipeline
CASE_LAST_RESORT = "last_resort"  # project code after every escalation of its kind took a turn and failed; the row names them as `rungs`

DEV_LADDER = (MODEL_HAIKU, MODEL_SONNET)  # the dev models a block of a task must have tried, from the cheapest up
RUNG_MARK = "back to a rung that took no turn"  # in the `why` of a dev run on a rung the ladder had skipped or whose session was empty
RUNG_WHY = RUNG_MARK + ": {model}"
RUNG_TEXT = "{brief}\n## tried so far\n{tried}\n## what stopped the task\n{stop}\n{reviews}"  # the rework file of that run
RUNG_NEVER = "never ran"
RUNG_UNKNOWN = "an escalation for this kind of step"
RUNG_MERGER = "merger of the conflict"
MERGE_KEY_RE = rf"(?<=-){BATCH_KEY_PREFIX}\d+\b"  # the merge key in the id of a step of its ladder

NO_ROUND_STEPS = (ACCEPTANCE_STEP,)  # steps whose red result has no fix round: nothing comes before the last resort
CHECK_ROUNDS = {FINAL_TEST_STEP: f"{KIND_FIX_PLAN}-test", WEBTEST_STEP: FIX_WEB_STEP}  # id prefix of a check -> its fix round
PR_READY_ROUNDS = ("pr-ready", f"{KIND_FIX_PLAN}-pr-")  # id prefix of the pull request check -> id prefix of its fix rounds
NUMBERED_STEPS = (f"{KIND_AUDIT}-", *CHECK_ROUNDS, PR_READY_ROUNDS[0], TEST_LINES_STEP)  # id prefixes of steps whose later runs end in -<n>: one subject

LAST_RESORT_ASK = "{ask}: {rungs}."
LAST_RESORT_BRIEF = (  # added to the prompt of a last-resort session
    "LAST RESORT: these asks are about the project's code, and every escalation of the pipeline ran and failed. What each tried, and how it ended: {asks} "
    "Read those reports, then fix the code yourself by another approach (cause `code`). There is no session after this one."
)
