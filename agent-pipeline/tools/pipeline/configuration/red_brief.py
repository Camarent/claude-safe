"""The brief of a dev that reworks a red Test line or task gate (pipeline/red_brief.py), and the check where that red began (pipeline/red_origin.py)."""

import re

RED_BRIEF_NAME = "red-checks-{task}-{id}.md"  # in the stage folder: the rework file of one dev run after a red check
RED_STOP_NAME = "red-stop-{task}.md"  # the same for the fixer or the lead, when the whole dev ladder left a check red
RED_BRIEF_RE = r"^red-(?:checks|stop)-.*\.md$"  # matches it: the driver writes it, so it is never an output of an agent
RED_RECORD_SUFFIX = ".origin.json"  # ends the name of the record of where a red began (pipeline/red_record.py), beside the report or the brief it is for
RED_RECORD_FLAG = "--origin"  # option of testrun.py and taskgates.py: the file for that record
RED_RECORD_LINES_MAX = 400  # lines of the stage branch run one record keeps, as the proof which files its red names
RED_NAMES_MAX = 10  # failing test names a brief shows per red command
RED_LINES_MAX = 15  # decisive output lines a brief shows per red command
RED_LINE_CHARS = 300  # characters kept of one of those lines and of the command
RED_LOCATION_LINES = 4  # a line that names the file and line of a decisive line is looked for this many lines above it
RED_COMPARE_LIMIT_S = (
    300  # seconds the comparison of red_origin for one red check step may take in all; what it did not answer by then is reported as not known
)

# the head of one red command in the output of testrun.py and taskgates.py: group 1 the Test line (without its start when the report was cut in it), group 2 a
# gate, group 3 any other command
RED_HEAD_RE = re.compile(r"^(?:`?(.+)` exited \d+:|gate [^:\n]+: FAILED \(\d+s\) (.+)$|FAIL \(\d+s\) (.+)$)", re.MULTILINE)
RED_CUT_RE = re.compile(r"\AVERDICT: \w+\n\.\.\.\n")  # the start of a script report whose first part was cut off (driver_script.SCRIPT_ELIDED)
RED_CUT_CMD = "(cut from the report)"  # the command of a red whose head went with that part
RED_TIMED_OUT_HEAD = " exited 124:"  # the head of a Test line that its time limit ended
# the first line under the head of a gate that its time limit ended
RED_TIMED_OUT_RE = re.compile(r"\A\s*(?:FAIL exit 124 \(log: |timed out after [\d.]+s \()")
# what ends its output: a green command, the environment block of a red gate run
RED_END_RE = re.compile(r"^(?:ok \(\d+s\) |gate process \()", re.MULTILINE)
RED_TEST_NAME_RES = tuple(  # one failing test, group 1 its name, per common form of runner output; a form not listed falls back to the decisive lines
    re.compile(pattern)
    for pattern in (
        r"^\s*--- FAIL: (\S+)",
        r"\b(?:FAILED|ERROR) (\S+::\S+)",
        r"\b(?:FAIL|ERROR): (\w+ \([\w.]+\))",
        r"^test (\S+) \.\.\. FAILED",
        r"^\s*not ok \d+ (?:- )?(.+)$",
        r"^\s*[\u2715\u2717\u00d7\u25cf] (.+?)(?: \(\d+(?:\.\d+)? ?m?s\))?$",
    )
)
RED_PASSED_NAME_RES = tuple(  # one passed test, group 1 its name, for the same runners; only a verbose run names them
    re.compile(pattern)
    for pattern in (
        r"^\s*--- PASS: (\S+)",
        r"\bPASSED (\S+::\S+)",
        r"^(\S+::\S+) PASSED\b",
        r"^(\w+ \([\w.]+\)) \.\.\. ok$",
        r"^test (\S+) \.\.\. ok$",
        r"^\s*ok \d+ (?:- )?(.+)$",
        r"^\s*[\u2713\u2714\u221a] (.+?)(?: \(\d+(?:\.\d+)? ?m?s\))?$",
    )
)
RED_ZERO_RE = re.compile(r"\b(?:0|no) (?:fail(?:ed|ures?)?|errors?)\b", re.IGNORECASE)  # a summary that counts none is no sign of a failure
RED_DECISIVE_RE = re.compile(
    r"\b(?:\w*error|\w*exception|fail(?:ed|ure|s)?|panic(?:ked)?|assert\w*|expected|undefined|unresolved|not found|cannot|timed out)\b", re.IGNORECASE
)
RED_LOCATION_RE = re.compile(r"[\w)\"']:\d+\b|\bline \d+\b")  # `path:12`, `line 12`

# the lines red_origin adds to a red report, one per answer; a brief takes them from the record, never from the text of a report
RED_ON_STAGE = "Red on the stage branch too, so the task did not break it: "
RED_IN_OWN_FILE = "In a file the task changed, so not compared with the stage branch: "
RED_ELSEWHERE = "Green on the stage branch and in no file the task changed, so the change of the task or this worktree (its files, its git settings) broke it: "
RED_UNKNOWN = "Not known whether the task broke it: "
RED_ORIGINS = (RED_ON_STAGE, RED_IN_OWN_FILE, RED_ELSEWHERE, RED_UNKNOWN)
RED_SEVERAL_REPOS = "the job holds several repos, and a throwaway checkout holds one"
# no word of the error itself: pipeline/classify.py reads the report, and a failed setup may say `command not found`
RED_NO_CHECKOUT = "the stage branch could not be prepared for the comparison"
RED_NOT_COMPARED = "its time limit ended it, so it was not compared: "

RED_BRIEF_HEAD = "These checks are red after the last dev run, newest first. Make each of them green; a DONE with one of them red is no result."
RED_STOP_HEAD = "These checks stayed red after the whole dev ladder."
RED_STOP_TRIED = "What each dev run reported, oldest first:"
RED_DROPPED = " (from before the job branch was rebased: check that it is still red)"
RED_NO_NAMES = "none named in the output"
RED_OWN_NOTE = (  # under the checks when one of them has the answer RED_ELSEWHERE or RED_UNKNOWN
    "A check above that was not red on the stage branch counts as broken by your change: correct your change, never the test."
)
RED_ALLOWED_NOTE = (  # under the checks when a red was reproduced on the stage branch
    "A check above that is red on the stage branch too is not the fault of the task. Fix it where the fault is, also outside the Predicted paths, but there "
    "only in a file that its red output names: any other file you change outside them now fails the task. Name the file and the proof in your report. "
    "When the fix needs another file, change none and say which one in a BLOCKED report."
)
RED_UNPROVED = (  # the line that fails the task; {files}: what has to go back
    "FAIL outside the Predicted paths: {files}. The last brief allows a change there only in a file that a red names which the stage branch has too, and none "
    "names these. Put them back as they were; when the fix needs one of them, say so in a BLOCKED report."
)
RED_SCOPE_NOTE = (  # reviewer brief; {path}: the newest rework brief of the task
    " {path} names a check that was red before the task: the dev was told to fix it where the fault is. A file outside the Predicted paths that was changed "
    "for that, and that the dev report names with the proof, is not out of scope. The shortcut checklist still holds for every changed file, these too: a "
    "weakened or deleted assertion is a finding."
)
