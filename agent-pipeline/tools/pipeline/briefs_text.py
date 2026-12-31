"""Brief texts: the fixed Bash and rule notes that the prompts carry, and how a report is written.
A rule that holds on every run lives in the agent file, not here."""

from .configuration import PRACTICES_DIR, QRUN_CHAIN_READ_ONLY, QRUN_WRAPPER, REPORT_WRITE_CMD, SCRATCH_DIR, WORK_DIR
from .configuration.status_marks import REPORT_TOOL_ASK, STATUS_KEYS_TEXT


def report_ask(what: str, allowed: str, command: str = REPORT_WRITE_CMD, keys: str = STATUS_KEYS_TEXT) -> str:
    """-> the brief text that tells a role to write WHAT with COMMAND, one of the verdicts ALLOWED. KEYS: the text on the fields it may give."""
    return REPORT_TOOL_ASK.format(what=what, command=command, allowed=allowed) + keys


def tail(a, rid, allowed, what="your full report", keys=STATUS_KEYS_TEXT) -> str:
    """The end of a brief: the scratchpad, how the report RID (WHAT, with a verdict of ALLOWED and the fields of KEYS) is written, and the reply."""
    return (
        f" Scratchpad for temp files and logs: {WORK_DIR}/{a.stage}/{SCRATCH_DIR}/ (write nothing temporary elsewhere; delete what you no longer need "
        f"when you finish)."
        f" {report_ask(f'{what} (.work/{a.stage}/reports/report-{rid}.md)', allowed, keys=keys)} Then reply with exactly: REPORT {rid}"
    )


BASH_NOTE = (  # every role: the Bash rules that cmd_guard denies when broken
    " One Bash command per call. `git -C <dir>` never `cd <dir>`: use `git -C <dir> <args>` (plain `git <args>` when your cwd is already the worktree), "
    "e.g. `git -C wt status`."
    f" One `{QRUN_WRAPPER}` call per Bash call: after it only `&& <another {QRUN_WRAPPER} call>` or"
    f" `&& <read-only command>` ({', '.join(QRUN_CHAIN_READ_ONLY)}), "
    f"e.g. `{QRUN_WRAPPER} -- pytest && ls out`."
    " No `;`, `&&`, `|` chains outside the qrun form: a pipe goes into a script in the scratchpad."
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
