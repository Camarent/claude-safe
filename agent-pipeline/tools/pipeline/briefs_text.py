"""Brief texts: the fixed Bash and rule notes that the prompts carry, and how a report is written.
A rule that holds on every run lives in the agent file, not here."""

import os

from .configuration import (
    BACKLOG_WRAPPER,
    PRACTICES_DIR,
    QRUN_CHAIN_READ_ONLY,
    QRUN_WRAPPER,
    REPORT_WRITE_CMD,
    REPORTS_DIR,
    SCRATCH_DIR,
    SCRATCH_PROMPT,
    WORK_DIR,
    report_input_path,
)
from .configuration.status_marks import REPORT_TOOL_ASK, STATUS_KEYS_TEXT


def report_ask(what: str, allowed: str, report: str, command: str = REPORT_WRITE_CMD, keys: str = STATUS_KEYS_TEXT) -> str:
    """-> the brief text that tells a role to write WHAT, the file REPORT (absolute), with COMMAND, one of the verdicts ALLOWED.
    KEYS: the text on the fields it may give."""
    return REPORT_TOOL_ASK.format(what=what, source=report_input_path(report), command=command, allowed=allowed) + keys


def scratch_note(folder: str) -> str:
    """-> the brief text on the scratch FOLDER of a session that may run its own scripts from it (claude_args scratch=); "" without one."""
    return f" {SCRATCH_PROMPT.format(folder=folder)}{OWN_SCRIPT_NOTE.format(folder=folder)}" if folder else ""


def tail(a, rid, allowed, what="your full report", keys=STATUS_KEYS_TEXT, own_scripts=False) -> str:
    """The end of a brief: the scratchpad, how the report RID (WHAT, with a verdict of ALLOWED and the fields of KEYS) is written, and the reply.
    OWN_SCRIPTS: the role may write a script to the scratchpad and run it; the brief then gives the one form its permissions take."""
    stage = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage)  # absolute: a dev session runs in its job worktree
    report = os.path.join(stage, REPORTS_DIR, f"report-{rid}.md")
    return (
        f" Scratchpad for temp files and logs: {stage}/{SCRATCH_DIR}/ (write nothing temporary elsewhere; delete what you no longer need "
        f"when you finish)."
        f"{OWN_SCRIPT_NOTE.format(folder=os.path.join(stage, SCRATCH_DIR)) if own_scripts else ''}"
        f" {report_ask(what, allowed, report, keys=keys)} Then reply with exactly: REPORT {rid}"
    )


OWN_SCRIPT_NOTE = " Your own script: write `{folder}/x.py` with the Write tool, then run `python3 -I {folder}/x.py`, this full path, alone in its call."

BASH_NOTE = (  # every role: the Bash rules that cmd_guard denies when broken
    " One Bash command per call. `git -C <dir>` never `cd <dir>`: use `git -C <dir> <args>` (plain `git <args>` when your cwd is already the worktree), "
    "e.g. `git -C wt status`."
    f" One `{QRUN_WRAPPER}` call per Bash call: after it only `&& <another {QRUN_WRAPPER} call>` or"
    f" `&& <read-only command>` ({', '.join(QRUN_CHAIN_READ_ONLY)}), "
    f"e.g. `{QRUN_WRAPPER} -- pytest && ls out`."
    " No `;`, `&&`, `|` chains outside the qrun form: separate calls."
    " `git diff` and `git show` may print only a summary: add `-p` for the patch."
    " Read files with the Read tool, several calls in one turn, never a chain of `cat` or `sed -n`; change them with the Edit tool, never `sed -i`."
    " No shell loop, no shell variable, no heredoc, no `env -C`."
    f" `{BACKLOG_WRAPPER} --help` and `{REPORT_WRITE_CMD.split()[0]} --help` are refused: your brief and your agent file give the form."
    " Read JSON/JSONL with `jq` (allowed, no approval), not python/node scripts:"
    " `jq -c 'select(.id==\"sd-170\")' f.jsonl`, `jq '.items|length' f.json`,"
    f" `jq -r '.items|to_entries[]|[.key,.value.ok,.value.bad]|@tsv' f.json`; recipes: {PRACTICES_DIR}/bash.md."
)

UNVERIFIED_RULE = " If the app cannot be served or an item cannot be verified, add a line `UNVERIFIED: <items>` (the verdict then becomes BLOCKED, never PASS)."

NO_CHECKOUT_NOTE = (
    " A retry after BLOCKED starts from a clean worktree: do not build on files an earlier try left, redo the task from the committed state."
    " Never run `git checkout --`, `git restore` or `git reset`."
    " Do not rewrite or revert a commit the lead made: build on it."
)
