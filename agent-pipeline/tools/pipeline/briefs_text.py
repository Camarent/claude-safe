"""Brief text constants: the fixed Bash and rule notes that the prompts carry. A rule that holds on every run lives in the agent file, not here."""

from .configuration import PRACTICES_DIR, QRUN_CHAIN_READ_ONLY, QRUN_WRAPPER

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
