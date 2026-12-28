"""Named settings of the stage's tuning knobs: error patterns that mark an environment failure, repair and rerun caps, gate skip paths, slice sizes, rework and review limits, and the names of the state files the stage writes. One owner: other modules import these from pipeline.configuration."""

ENV_ERROR_PATTERN = r"No module named|ModuleNotFoundError|no config path|command not found"  # regex: a failing output that names a missing environment piece (the repair step may fix it)
ENV_REPAIR_MAX = 1  # how many environment repair attempts a failing step gets before it is reported
STALE_RERUN_MAX = 1  # how many times a dispatch that ended with no report is re-run on its own (canned note) before the lead decides
DOC_PATHS = ("*.md",)  # changed-file globs of docs files
GATE_SKIP_PATHS = DOC_PATHS  # changed-file globs that never trigger a task gate (docs only)
LEAD_SLICE_CHARS = 6000  # chars of code slices a brief carries under the code leads (no Pattern file named)
LEAD_SLICE_CHARS_WITH_PATTERN = 3000  # chars of a brief the lead reads when a pattern file is named
ESCALATE_DRAFT_CHARS = 4000  # chars of each Sonnet draft file (Plan.md, TASKS.md) the Opus plan rerun is handed
HAIKU_REWORK_TRIES = 1  # rework rounds a Haiku dev gets before the task escalates
RETRY_NOTE_MAX = (
    500  # chars of a retry --note; a longer note is refused before any write (the long value goes in a file under RETRY_NOTE_DIR, named by retry --note-file)
)
RETRY_NOTE_DIR = ".work/{stage}/notes"  # folder of the stage's retry note files; retry --note-file accepts only a file under it
LEAD_NOTE_CHARS = RETRY_NOTE_MAX  # chars of a lead retry note kept in the brief: the whole accepted note, never cut
GATE_OUTPUT_CHARS = 1500  # chars of the driver test-run output (the tail) the reviewer brief carries
REVIEW_DOCS_MAX_TURNS = 12  # `--max-turns` of a docs review session
DENIAL_LOG_NAME = "denials.log"  # file in the stage folder that collects permission denials of headless sessions
PGID_FILE_NAME = "wave.pgid"  # file in the stage folder that holds the process group id of a running wave driver
IN_FLIGHT_FILE_NAME = "wave.in-flight"  # file in the stage folder that holds the running wave driver's pid and the ids of its in-flight dispatches
SQUASH_MSG_FILE = "SQUASH_MSG"  # file in the git dir that git writes on `merge --squash`; a leftover one means an interrupted squash
STOP_SIGNALS = ("SIGTERM", "SIGINT", "SIGHUP")  # signals that stop the wave driver: kill every live session group, then exit
BACKGROUND_TIMEOUT_MS = 7200000  # ms: the harness maximum for a run_in_background command; the driver launch line and ORCHESTRATOR.md name it
DRIVER_CMD_NAME = "cs-wave"  # the driver command the launch line names when the repo sets no launcher (launcher_guard.py)
INIT_PID = 1  # a driver running as this pid (container init) does not take SIGHUP as a stop: the hangup stays optional
REEXEC_ENV = "PIPELINE_DRIVER_REEXEC"  # env var the driver sets before it re-execs itself after a merge that changed the tools: the merge sha; a restarted driver that sees the same sha does not re-exec again
MERGE_RESIDUE_FILE = "merge-residue.txt"  # file in the stage folder that lists merge leftovers a later merge must clean up
DB_START_PREFIX = "db-start:"  # CLAUDE.md line prefix (`db-start: <cmd>`) that names the command a brief passes as its DB start line
STATUS_LINE_FORMAT = "{task} {step} {verdict} {round_word} {round}, {next}"  # wave status line of a task that a reviewer sent back: the step, its FAIL verdict, the round and the next action
STATUS_LINE_PLAIN = "{task} {step} {verdict}"  # wave status line of a task whose last report is not a pass and not a rework
STATUS_LINE_RUNNING = "{task} {step} running"  # wave status line of a task whose last event is a dispatch with no report yet
STATUS_LINE_DONE = "{task} done"  # wave status line of a finished task (reviewer PASS, a finished step, or a skip)
STATUS_LINE_OPEN = "{task} open"  # wave status line of a task with no dispatch or report since its last retry
STATUS_LINE_PASSED = "passed {passed}/{total}"  # wave status line counting the finished tasks over all tasks
STATUS_LINE_RUNNING_LIST = "running: {running}"  # wave status line naming the steps that run now, comma-joined
STATUS_FEATURE_COST_FORMAT = (
    " · feature ${total:.2f} (fixer ${fixer:.2f}, {share})"  # progress status line suffix: the feature's total USD, the fixer's USD and its share of the total
)
ROUND_WORD = "round"  # word before the reviewer round number in a status line
STATUS_NEXT_RETRY = "dev retrying"  # next action shown after a reviewer FAIL of the current round
STEP_LABEL_REVIEW = "review"  # step name of the reviewer role in a status line
RETRY_FROM_FLAG = "--from"  # the `orch.py retry` flag that names the step to restart from (`review`: the dev is DONE, only the reviewer reruns)
RETRY_DISCARD_FLAG = (
    "--discard"  # the `orch.py retry` flag that drops the uncommitted tracked edits of a job worktree; without it a retry with such edits is refused
)
VERIFY_REPORT_LABEL = "retry --verify"  # the first words of a report retry --verify writes: it re-runs no dev, so no mutation is asked of it
VERIFY_REPORT_FILE_PATTERN = r"report-retry-\d+\.md"  # regex of the file name retry --verify gives its own report (`report-retry-N.md`); the report preflight exempts only a file of this name that reads `VERDICT: DONE`
EVENT_LINE_FORMAT = (
    "{task} {event} {role} {verdict}"  # one line the driver prints per orch.jsonl step event as it happens: task, event kind, role, verdict (blank when none)
)
TASK_STATE_DONE, TASK_STATE_FAILED, TASK_STATE_OPEN = "done", "failed", "open"  # per-task states of the step state summary
FOLLOW_INTERVAL_S = 2  # seconds `cs-wave status --follow` waits between two polls of the stage log
FOLLOW_IDLE_POLLS = 3  # polls in a row with no running step after which `cs-wave status --follow` ends with the stage
FIX_ROUNDS_MAX = 2  # fix rounds of the audits of a code stage (the second one goes to the lead when its audits still say FIXES)
REPORT_ONLY_FIX_ROUNDS = 1  # fix rounds of the audits of a stage whose tasks are all `Type: report`: a report has no code to fix twice
GATE_SMOKE_MODULES = ("pytest",)  # modules the gate env must import before a stage dispatches; one that does not import blocks the stage in preflight
GATE_SMOKE_ARGV = (
    "uv",
    "run",
    "--frozen",
    "--no-sync",
    "--project",
    "{repo}",
    "python",
    "-I",
    "-c",
    "import {module}",
)  # command that runs the import smoke in the gate env (the uv venv scripts/dev.sh uses); {repo} and {module} are filled in
GATE_PROJECT_FILES = ("pyproject.toml",)  # project files that make a repo a Python project; the gate-env smoke runs only in a repo that has one
VIBE_NO_VERDICT_RETRIES = 1  # re-runs on vibe of a session whose report file has no VERDICT line, before the role falls back to claude
VIBE_NO_VERDICT_NOTE = (
    "Your report file has no VERDICT line. Finish the report and end it with its VERDICT line, then answer."  # text added to the prompt of that re-run
)
VIBE_REPORT_ONLY_NOTE = "The work is already committed ({range}). Change no code. Run the task's Test lines, write the report and end it with its VERDICT line, then answer."  # text put in front of the prompt when a no-verdict session committed work (HEAD moved): a report-only re-run on vibe, or the claude fallback of a re-run that still gave no report; {range} is the commit range
VIBE_REPORT_ONLY_CAP_S = 600  # seconds the report-only re-run may take (within the time cap left); smaller than VIBE_TIME_CAP_S: it only writes the report
VIBE_SAME_REFUSAL_STOP = 2  # refusals of one rule (the same refusal text, backticked spans and absolute paths replaced) after which a vibe run stops; the total cap VIBE_MAX_DENIALS still applies to all rules; 0 = no same-rule stop
GIT_LOCK_RETRY_CMDS = (("commit",), ("worktree", "add"))  # git subcommands gitx.run_locked retries when they fail on a lock file; every other call runs once
GIT_REFLOG_ENV = "GIT_REFLOG_ACTION"  # env git reads for the action name it writes to the reflog
GIT_REFLOG_PIPELINE = "pipeline"  # action gitx sets on the pipeline's own head moves: ptest's head-moved guard ignores them
ENV_IN_PTEST = "ORCH_IN_PTEST"  # env ptest sets in every test process: gitx then marks nothing, so a head move made by a test never counts as the pipeline's
GIT_HEAD_MOVE_CMDS = frozenset({"cherry-pick", "commit", "merge", "pull", "rebase", "reset", "revert"})  # git subcommands that move HEAD on a branch
GIT_LOCK_MARKERS = ("index.lock", "Unable to create")  # text in a git failure that says a lock file is held
GIT_LOCK_RETRY_MAX = 3  # retries of a commit or worktree add that failed on a lock file (the first try is not counted)
GIT_LOCK_RETRY_S = 0.5  # seconds gitx.run_locked waits between two tries of a locked git call

# web and UI check settings: the browser check and the screenshot step
WEB_CHECK_SKIP_KEY = "web_check_skip_paths"  # the PROJECT_DEFAULTS key: changed-file globs (list of strings) that a commit after the web check may touch and keep its report current; [] = none
# the PROJECT_DEFAULTS key: shell-style command (split with shlex, no shell) that takes screenshots into the folder;
# `{out}` is replaced by that folder; unset = no screenshot step
UI_SHOTS_CMD_KEY = "ui_shots_cmd"
# the PROJECT_DEFAULTS key: output folder of the screenshot command, below the repo; unset = the stage work folder ui-shots
UI_SHOTS_DIR_KEY = "ui_shots_dir"
UI_SHOTS_DIR_DEFAULT = "ui-shots"  # folder under the stage work folder when ui_shots_dir is unset
# file-name globs of shared styling: a stage that changes one gives the ux-reviewer every screen, not only the changed ones
UI_SHARED_STYLE_GLOBS = ("*.css", "*.scss", "*.sass", "*.less", "*theme*", "*style*")

# the tuning, check and review entries of PROJECT_DEFAULTS; defaults.py merges this dict in
__project_defaults__: dict = {
    WEB_CHECK_SKIP_KEY: list(
        GATE_SKIP_PATHS
    ),  # changed-file globs a commit after the web check may touch (docs only) and keep its report current; [] = any change makes it stale
    UI_SHOTS_CMD_KEY: None,  # see UI_SHOTS_CMD_KEY above
    UI_SHOTS_DIR_KEY: None,  # see UI_SHOTS_DIR_KEY above
    "webtest_tools_available": True,  # false where headless sessions get no browser MCP tools: the final browser check is then recorded as `UNVERIFIED-WEB: skipped: no browser tools` (visible in its report, the retro digest and the PR body) and does not block the stage
    "webtest_requires_tools": ["mcp__chrome-devtools"],  # tool-name prefixes the browser check needs; [] = never skip it
    "webtest_build": None,  # optional build command: the web-tester runs it first on the stage branch checkout and serves only that fresh build, naming the commit in its report; None = brief unchanged
    # docs freshness audit (freshness-auditor, Haiku): once per feature, in its finish phase, beside sec and arch; false = no audit
    "docs_fresh_audit": True,
    "manual_review_docs": [],  # doc paths (repo-relative) the acceptance reviewer reads with the diff to judge each `eyes:` item; [] = none listed
    "manual_review_retries": 1,  # extra reviewer calls, each for the `eyes:` items the previous reply left without a MANUAL line; 0 = none
    "quality_tools": None,  # {".ext": ["tool", ...]} for the advisory quality run (audit/qualityrun.py); None = QUALITY_TOOLS. Python/C++ tools run only when listed here, e.g. {".py": ["ruff", "mypy"], ".cpp": ["clang-tidy", "cppcheck"]}
    "tool_settings": {},  # {key: value} overriding a named tool setting (configuration/literals.py `tool_setting`); env CS_<NAME> wins over it
    "ci_available": True,  # false where no CI runs for the repo: pr-ready and master-merged skip the CI waits and merge on green local gates, and say so
    "serve_commands": [],  # extra command prefixes servectl may start (the project's own dev server), e.g. ["npm run serve"]; the loopback static server is always allowed (SERVE_DEFAULT_COMMANDS). A prefix ending in <port> takes exactly one port word
}
