"""The brief of a dev that reworks a red Test line or task gate (pipeline/red_brief.py), and the check where that red began (pipeline/red_origin.py)."""

import re

RED_BRIEF_NAME = "red-checks-{task}-{id}.md"  # in the stage folder: the rework file of one dev run after a red check
RED_BRIEF_RE = r"^red-checks-.*\.md$"  # matches it: the driver writes it, so it is never an output of an agent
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
RED_ZERO_RE = re.compile(r"\b(?:0|no) (?:fail(?:ed|ures?)?|errors?)\b", re.IGNORECASE)  # a summary that counts none is no sign of a failure
RED_DECISIVE_RE = re.compile(
    r"\b(?:\w*error|\w*exception|fail(?:ed|ure|s)?|panic(?:ked)?|assert\w*|expected|undefined|unresolved|not found|cannot|timed out)\b", re.IGNORECASE
)
RED_LOCATION_RE = re.compile(r"[\w)\"']:\d+\b|\bline \d+\b")  # `path:12`, `line 12`

# the lines red_origin adds to a red report, one per answer; a brief and the reviewer's scope note read them by these first words
RED_ON_STAGE = "Red on the stage branch too, so the task did not break it: "
RED_IN_OWN_FILE = "In a file the task changed, so not compared with the stage branch: "
RED_ELSEWHERE = "Green on the stage branch and in no file the task changed, so the change of the task or this worktree (its files, its git settings) broke it: "
RED_UNKNOWN = "Not known whether the task broke it: "
RED_ORIGINS = (RED_ON_STAGE, RED_IN_OWN_FILE, RED_ELSEWHERE, RED_UNKNOWN)
RED_NOT_OWN = (RED_ON_STAGE, RED_ELSEWHERE)  # the answers that allow a fix outside the Predicted paths

RED_BRIEF_HEAD = "These checks are red after the last dev run, newest first. Make each of them green; a DONE with one of them red is no result."
RED_DROPPED = " (from before the job branch was rebased: check that it is still red)"
RED_NO_NAMES = "none named in the output"
RED_ALLOWED_NOTE = (  # under the checks when one of them has such an answer
    "A check above that is red on the stage branch too is not the fault of the task. For one that is green there and in no file the task changed, find out "
    "first whether your change broke it: then correct your change. Else fix it where the fault is, also in a test file outside the Predicted paths, and name "
    "that file and the proof in your report."
)
RED_SCOPE_NOTE = (  # reviewer brief; {path}: the newest brief with such a check
    " {path} names a red check that may not be the fault of the task: the dev was told to fix it where the fault is. A file outside the Predicted paths "
    "that was changed for that, and that the dev report names with the proof, is no finding."
)
