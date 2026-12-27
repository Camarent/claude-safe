"""Brief text constants: the fixed Bash, navigation, rule and scope notes that the dev, fix and reviewer prompts carry."""

from .configuration import PRACTICES_DIR, QRUN_CHAIN_READ_ONLY, QRUN_WRAPPER

BASH_NOTE = (  # every role: the Bash rules that cmd_guard denies when broken
    " One Bash command per call. `git -C <dir>` never `cd <dir>`: use `git -C <dir> <args>` (plain `git <args>` when your cwd is already the worktree), "
    "e.g. `git -C wt status`."
    f" One `{QRUN_WRAPPER}` call per Bash call: after it only `&& <another {QRUN_WRAPPER} call>` or"
    f" `&& <read-only command>` ({', '.join(QRUN_CHAIN_READ_ONLY)}), "
    f"e.g. `{QRUN_WRAPPER} -- pytest && ls out`."
    " No `;`, `&&`, `|` chains outside the qrun form: a pipe goes into a script file."
    " Model set on every Agent call."
    " Read JSON/JSONL with `jq` (allowed, no approval), not python/node scripts:"
    " `jq -c 'select(.id==\"sd-170\")' f.jsonl`, `jq '.items|length' f.json`,"
    " `jq -r '.items|to_entries[]|[.key,.value.ok,.value.bad]|@tsv' f.json`; recipes: practices/bash.md."
)
NAV = (
    f' First search for code with `lp find "question"`, `lp nav def FILE SYMBOL`, `lp nav refs FILE SYMBOL` or `lp nav outline FILE`; grep only to '
    f"confirm literal text afterwards. Offload to the local model (no paid tokens): `lp judge|review` for criteria and diff checks, `lp bulk|pack` for "
    f"long reads (see {PRACTICES_DIR}/code-nav.md)." + BASH_NOTE
)

UNVERIFIED_RULE = " If the app cannot be served or an item cannot be verified, add a line `UNVERIFIED: <items>` (the verdict then becomes BLOCKED, never PASS)."

NO_CHECKOUT_NOTE = (
    " A retry after BLOCKED starts from a clean worktree: do not build on files an earlier try left, redo the task from the committed state."
    " Never run `git checkout --`, `git restore` or `git reset`."
    " Do not rewrite or revert a commit the lead made: build on it."
)

# dev brief: a file outside the predicted paths is allowed when a red gate or the Test line needs it
DEV_SCOPE_NOTE = (
    " Predicted paths are a hint, not a limit: when a red gate or your Test line needs another file, edit it and keep it;"
    " never revert a correct fix to fit the scope. The driver records extra files by script."
)

# reviewer brief: a doc edit forced by a named gate is in scope, not a finding
REVIEW_DOC_FORCED_NOTE = (
    " A doc edit forced by a named gate (a link-check test on a deleted module) is in scope: do not fail it for a file missing from the predicted paths."
)

# dev brief: the job worktree root is the cwd; every path the dev writes stays relative to it
WORKTREE_NOTE = (
    " Your job worktree root is your current directory: edit files only with paths relative to it or absolute paths under it; never a path into the main "
    "checkout."
)
