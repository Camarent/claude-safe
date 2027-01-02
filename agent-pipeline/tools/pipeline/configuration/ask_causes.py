"""The cause classes of an open ask of a stopped driver, what puts an ask in a class, and the lines that name them (ask_cause.py).

The fixer exists for faults of the pipeline. An ask whose cause is the project's code, or a decision, is never sent to it."""

from .event_causes import CAUSE_QUALITY_RUN, CAUSE_RELATED_TESTS, CAUSE_TASK_GATES, CAUSE_TEST_RUN, CAUSE_VERIFY
from .flags import FINAL_TEST_STEP, TEST_LINES_STEP
from .limits import ACCEPTANCE_STEP
from .merge_steps import FIX_GATE_KEY_STEP_PREFIX, MERGE_KEY_STEP_PREFIX
from .pr_gates import ALERTS_MARK, CHECKS_RED_MARK, CI_RED_PREFIX, PR_GATES_RED_MARK
from .verdicts import AUDITORS, ESCALATE, FAIL, FIXES, MERGER, REVIEWER, TESTER, WEB_TESTER

ASK_CODE = "project code"  # a red check, a finding or a failed review: work for a dev task or the lead
ASK_DECISION = "a decision"  # the spec contradicts itself, or no try can help: only the lead or the owner can say
ASK_PIPELINE = "pipeline"  # a bad plan file, a broken state, a tool or environment fault, or nothing known: the fixer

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

FIXER_REASON_CAUSE = (  # why no fixer session starts on an ask; the lead gets this line
    "ask {ask}: {verdict} of the {role} is {cause}, not a pipeline fault, so no fixer runs; "
    "the lead reads {report}, settles it, then retries {ask} or skips it with a note"
)
NO_REPORT_FILE = "the block text"  # stands for the report path in that line when the event names none
BACKLOG_REASON_CAUSE = "the lead must act: {reason}"  # the note of a batch given up on such an ask; {reason}: the line above
BLOCKED_NOTICE_CAUSE = "Blocked, for the lead session: {reasons}"  # the last line of the blocked message when no question is open for the owner
