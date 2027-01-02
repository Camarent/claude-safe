"""The fix of a finding an examiner proved by script: the task a script writes for it, the one extra round after the second look, and what
becomes of an entry that is still not met after that (exam_fix.py, exam_last.py)."""

from .entry_flow import RERUN_DIFFERS, RERUN_NOT_RUN

EXAM_LAST_PLAN = "fix-plan-exam"  # step id of the plan of the extra round: a script writes its tasks, one per finding
# field of the retry event that opens the last look of an entry again as its scripts show another result before landing; its value: the step that ran them
LATE_RETRY_KEY = "late_proof"
LATE_RETRY_NOTE = "the proof scripts show another result on the commit that lands"
LATE_LANDING_SUFFIX = "-landing"  # of the step right before the merge: it runs when the branch has another head than the one the scripts ran on
LATE_LANDING_NOTE = "the branch moved after the proof scripts ran: they run on the commit that lands"
LATE_WHY = "before landing: the proof scripts of the entries run once more when a commit came after their last run"
EXAM_RERUN_TOOL = "pipeline/exam_rerun.py"  # the script steps of the examiners' scripts
PROOF_LINE_MARK = f"{EXAM_RERUN_TOOL} check "  # in a Test line that runs a proof script
PROOF_NOT_RUN_EXIT = 69  # its exit code when the script could not run there: neither red nor green, the next look of the examiner judges the finding
PROOF_NOT_RUN_NOTE = "`{c}`: no result here, so this line counts neither as green nor as red; an examiner judges the finding after the merge:\n{out}"
PLAN_BY_SCRIPT_WHY = "each finding has a proof script: one fix task per finding, written by script"
LAST_PLAN_WHY = "the second look still finds a proved fault: one more fix task per finding, the last round"

# a fix task for one proved finding, {check}: the command that runs its proof script on the checkout it stands in
FIX_TASK_TITLE = "{entry} fix finding {finding} of its examiner"
FIX_TASK_TEXT = """# {task}: {title}
Audit-fix: yes
Entry: {entry}
Answers: {ref}
UI: no
Covers: none
Predicted paths: {paths}
No-change: allowed

Goal: the fault an examiner proved for {entry} is gone: {text}
{tried}
The examiner's script shows this fault by running the code. The Test line runs that script on the files of this job: it passes when the script says that
the fault is gone. Commit before you run it: a script may read the last commit. Do not edit the script. Fix the cause in the files above; another file
only when the cause is there. When it says `could not run`, leave the script alone and finish with your own test: an examiner judges the finding later.

Test: {check}
Done: C1: the Test line passes, or says that the script could not run here.
C2: the same fault with another input of the same kind is gone too: the fix handles the case, not the input of the script.
C3: a test of the project covers the case of the finding.
C4: a limit, cap, threshold or skip the fix adds is tried on the data the finding names, and the entry still gets its result there.
Mutation check: undo the fix; the test of C3 fails.
turns <= 30
Reply in 3 lines: files changed, test result, ESCALATE.
"""

FIX_TASK_TRIED = (  # {tried} of that text, for a task of the extra round; {runs}: the tasks of the first round on this finding and how each run ended
    "\nAn earlier fix did not remove this fault, so do not repeat it. What was tried:\n{runs}\n"
)
FIX_TASK_RUN = "- {task} on {model}: {said}; its change: {patch}"

GIVEN_UP_NOTE = "extra round, {task}: the dev steps ended without a fix ({verdict} of {role}); the proof script decides on the branch as it is"

EXAM_UNMET_WAY_OUT = (  # the lead's message when an entry is not met after the extra round and the rest cannot land without a decision, {why}
    "; the entry is not met after its extra fix round, and {why}. Fix it on the branch and retry {step}, or skip {step} to land it as it is: the entry "
    "then stays in the backlog, blocked"
)
UNMET_SHARED = "its code shares {files} with {others}"
UNMET_ALONE = "no other entry of this stage is met"
UNMET_UNKNOWN = "the files its tasks changed are not on record"
UNMET_FILES_SHOWN = 5  # files that message names

PROOF_LOST_STATES = {RERUN_NOT_RUN: "could not run", RERUN_DIFFERS: "gave two results"}  # state of a rerun that decides nothing -> {state} of PROOF_LOST_LINE
UNMET_LINE = "NOT MET: {entry}: {text}"  # how the PR body, the merge message and the end message show an entry that lands not met
UNMET_REASON = "NOT MET in {batch}: {text}"  # why such an entry is blocked in the backlog when a second batch leaves it not met
# the note at the end of the detail of such an entry, for the batch {batch}; {text} holds no square bracket. Only this very form, at the very end, is taken
# for a note of an earlier batch and replaced: what the owner wrote stays, also when it holds the same words
UNMET_NOTE = "[" + UNMET_REASON + "]"
UNMET_NOTE_RE = r"(?:^| )\[NOT MET in (\S+): [^\[\]]*\]$"
UNMET_BRACKETS = {ord("["): "(", ord("]"): ")"}

PROOF_LOST_LINE = "PROOF NOT RUN: {entry}: {finding}: proof script {state} at landing: {said}"  # in the PR body, the merge message and the end message
