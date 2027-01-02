"""The parts of a dev and a reviewer brief that came with the handoff note: the note itself, the task text, the guideline text and the code map."""

HANDOFF_KEY = "handoff"  # status block of a dev: the note for whoever works on these files next, a list of lines or HANDOFF_NONE
HANDOFF_ASKED_KEY = "handoff_asked"  # dispatch event field: True when the brief of this dev session asked for the note
HANDOFF_NONE = "none"  # the answer of a dev that has nothing to hand on
HANDOFF_MAX_LINES = 10
HANDOFF_LINE_CHARS = 300  # longest line of a note
HANDOFF_CUT_MARK = " [cut]"  # ends a line `cs-report write` cut to HANDOFF_LINE_CHARS
HANDOFF_CUT_LINES = "[{count} more lines cut]"  # the last line of a note it cut to HANDOFF_MAX_LINES
HANDOFF_NOTES_CHARS = 6000  # most text of the notes one brief carries: a last task may depend on the whole stage
HANDOFF_LEFT_OUT = "Left out for their size, the notes of: {tasks}."

HANDOFF_SHAPE = f'a list of at most {HANDOFF_MAX_LINES} lines of at most {HANDOFF_LINE_CHARS} characters, or "{HANDOFF_NONE}"'
HANDOFF_DEV_NOTE = (
    f" A DONE report carries the field `{HANDOFF_KEY}`, the note for whoever works on these files next: {HANDOFF_SHAPE}. It names each new or renamed"
    " name with its file, each decision the task text did not fix, and each trap; nothing that the task text or the diff's file list says already."
    f' The field may be left out only if an earlier report of this task has one: then, and with "{HANDOFF_NONE}", that note stays. A new note replaces it,'
    " so write it whole."
)
HANDOFF_MISSING = f"the field `{HANDOFF_KEY}` is missing: the note for whoever works on these files next, {HANDOFF_SHAPE}"
HANDOFF_DEPENDS_HEAD = "Notes of the tasks this task depends on, by their devs; where a note and the tree differ, the tree is right:"
HANDOFF_REVIEW_HEAD = "Note of this task's dev for the next one on these files; a line the diff does not bear out is a nit:"

SHARED_MARK = "Rules of this session, the same for every task:"  # starts the text a session gets beside its prompt; vibe_prompt finds it by this
SYSTEM_KEY = "system"  # dispatch field: that text
REPORT_FIELDS_HEAD = "The fields of your report file, which the end of your task brief names."
GUIDELINES_POINTER = " Guideline files for these paths, to look a rule up in when a finding rests on it: {files}."
TASK_TEXT_MARK = "# The task of this session"  # starts the heading over the task text; provider_vibe reads no session limit from what follows
TASK_TEXT_HEAD = TASK_TEXT_MARK + " (the whole text of {path}; do not open that file)"
TASK_TEXT_END = "# End of the task"
TASK_TEXT_NONE = "(the task file is missing or empty: reply BLOCKED and name it)"
GUIDELINES_HEAD = "# Guidelines for the files of your task (whole files; do not open them)"

CODE_MAP_HEAD = "Code map of the tree this job started from:"
CODE_MAP_FILE_NAMES = 40  # definitions listed per predicted file
CODE_MAP_MARKED_NAMES = 10  # names the task text marks as code that are looked up
CODE_MAP_CHARS = 6000  # size of the whole map
