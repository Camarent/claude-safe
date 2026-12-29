"""Limits, timeouts, caps and event names of the pipeline (one named value each)."""

import os
import re

from pipeline import cmdnames

from .layout import WORK_DIR
from .paths import cs_index
from .verdicts import MODEL_HAIKU, MODEL_SONNET

# limits
NOTES_KEY_MIN_CHARS = 2  # a phase name or path key this short or shorter selects no plan-notes line (phase_context._notes_lines)
MAX_ROUNDS = 2  # failed review rounds before the lead is asked
MAX_TRIES = 4  # runs of one role (dev, reviewer) per task, any model; a fifth goes to the lead
REVIEW_EXTRA_ROUNDS = 1  # extra dev rounds after the last failed review round (MAX_ROUNDS), each with the verbatim findings; 0 = the lead is asked at once
EXTRA_ROUND_WHY = "extra review round: the dev reworks the verbatim text of every failed review"  # dispatch reason of an extra dev round (counted from the log)
NIT_PASS_WHY = "nit-only review FAIL after the failed rounds: PASS with the nits as notes"  # noqa: S105  # a log reason text, not a password  # nosec B105  # a log reason text, not a password; reason of the PASS report that closes such a task (its file names the nits)
NIT_TIER_ROUNDS = (
    MAX_ROUNDS  # failed review rounds after which a nit-only review FAIL closes as PASS, its nits appended to BACKLOG_NOTES_PATH; before it the dev reworks
)
DOCFIX_REPEAT_FAILS = 2  # failed review reports in a row that must repeat the same docs-only one-line finding before the docs fix runs by script
REVIEW_SKIP_RC = 3  # `lp review` exit code for "skipped: diff too big"; callers treat it as no review, never as FAIL
LOCAL_CONTEXT_TOKENS = 131072  # the Strata launch `--max-context`: one request must fit it
LOCAL_ANSWER_TOKENS = 5000  # thinking + answer budget of a pre-review call
LOCAL_PROMPT_OVERHEAD_TOKENS = 4000  # rules, criteria and brief around the reviewed text
EST_ASCII_CHARS_PER_TOKEN = 3.5  # pipeline.util.est_tokens: ASCII text; any other character counts as one token (conservative)
PREREVIEW_INPUT_TOKENS = min(
    int((LOCAL_CONTEXT_TOKENS - LOCAL_ANSWER_TOKENS - LOCAL_PROMPT_OVERHEAD_TOKENS) * 0.85), 40_000
)  # est. tokens one pre-review call may send; start conservative; raise after timing real inputs (5k/20k/50k/90k tokens) on an idle model; the computed figure (window - answer - prompt - 15% safety, 103762) is the hard ceiling; more is SKIPPED, never chunked
PREREVIEW_DIFF_CHARS = int(
    PREREVIEW_INPUT_TOKENS * EST_ASCII_CHARS_PER_TOKEN
)  # prereview.py: diff chars read per repo from the job worktree: a longer one is over the token budget anyway, so a cut diff is skipped, not reviewed half
PREREVIEW_FINDINGS_MAX = 20  # findings one pre-review call may report
PREREVIEW_LP_TIMEOUT_S = (
    900  # prereview.py: one `lp review`/`lp judgefiles` call: slot wait + a ~100k-token prefill (the model request itself times out at 600 s in askmodel)
)
PREREVIEW_GIT_TIMEOUT_S = 60  # prereview.py: `git diff HEAD` of an uncommitted task
PREREVIEW_FILE_EXTS = (".md", ".txt", ".tsv", ".csv", ".json", ".jsonl")  # prereview.py file mode: deliverable files it judges (scripts and tests are not)
REASON_CUT = 200  # prereview.py: chars of an lp review note kept in a skip or unclear reason
DIFF_SHA_LEN = 16  # prereview.py and steps.py: hex chars of the diff hash that marks an unchanged diff
PIPELINE_EXCLUDES = (
    "pipeline.json",
    "AUDIT.md",
    ".pipeline/",
    ".work/",
    ".wt/",
    ".audits/",
    ".code-index/",
    ".notes/",
)  # prepare_repo.py: local pipeline files, never tracked
EXCLUDE_FILE = "info/exclude"  # prepare_repo.py: path under the git dir, resolved with `git rev-parse --git-path`
GITIGNORE_FILE = ".gitignore"  # prepare_repo.py: the repo's tracked ignore file, gets the same entries as the exclude file
LANG_IGNORES = (
    (("pyproject.toml", "setup.py", "requirements.txt", "*.py"), ("__pycache__/", "*.pyc", ".venv/", ".coverage", ".coverage.*", ".pytest_cache/")),
    (("package.json",), ("node_modules/", "dist/")),
    (("Cargo.toml",), ("target/",)),
)  # prepare_repo.py: marker names or `*` globs in the repo root -> .gitignore lines for that language (only detected languages get lines; untracked build output stops the dirty-tree preflight)
GITATTRIBUTES_FILE = ".gitattributes"  # prepare_repo.py: the repo's tracked attributes file, gets GITATTRIBUTES_LINES when a notes or changelog file exists
GITATTRIBUTES_LINES = (
    ".notes/backlog.md merge=union",
    "{changelog} merge=union",
)  # prepare_repo.py: union merge keeps both sides of parallel appends; {changelog} = the changelog_file setting
AUDIT_TOOLS_TAG = "audit-tools"  # prepare_repo.py: info string of the AUDIT.md fenced block checked for malformed lines
AUDIT_TOOLS_MIN_FIELDS = 4  # `name | cwd | command | parser` (audit/audit_run.py rejects fewer)
WORKTREES_KEY = "worktrees"  # prepare_repo.py: pipeline.json key reported (and added with --add-worktrees) when missing
PIPELINE_JSON = "pipeline.json"  # prepare_repo.py: project settings file name
DEV_SCRIPT = "scripts/dev.sh"  # prepare_repo.py: the repo's dev script; its `fmt` case is the formatter prepare-repo names
DEV_SCRIPT_FMT_CASE = r"^\s*fmt\)"  # prepare_repo.py: regex of the `fmt)` case line in DEV_SCRIPT
DEV_SCRIPT_FMT_SUBCOMMAND = "fmt"  # prepare_repo.py: the DEV_SCRIPT argument that formats the changed files
RUFF_BIN = ".venv/bin/ruff"  # prepare_repo.py: the project venv's ruff, the formatter when DEV_SCRIPT has no fmt case
RUFF_FORMAT_ARGS = "format"  # prepare_repo.py: the ruff subcommand that formats files
CLAUDE_FILE = "CLAUDE.md"  # prepare_repo.py: workspace notes file that may get the `## Docs` section
DOCS_HEADING = "## Docs"  # heading final-docs looks for in CLAUDE_FILE
DOCS_SECTION_TEMPLATE = "{heading}\n\nDocs folder: `{dir}/`\n"  # prepare_repo.py: the section written when the repo has a docs folder
CONVENTIONS_HEADING = "## Conventions"  # prepare_repo.py: heading of the section written after `## Docs` in a new CLAUDE.md
CONVENTIONS_SECTION_TEMPLATE = (
    "{heading}\n\n"
    "- One fact lives in one doc; other docs link to it.\n"
    "- Module contracts live under `{dir}/modules/`.\n"
    "- No machine counts or line numbers in hand-written docs.\n"
    "- A docs change ships in the same stage as the code change.\n"
)  # prepare_repo.py: the section written with the docs section (same condition)
LANG_MARKERS = (
    ("cpp", ("CMakeLists.txt", "meson.build", "*.cpp", "*.cc", "*.hpp"), ("", "src")),
    ("rust", ("Cargo.toml",), ("",)),
    ("typescript", ("tsconfig.json",), ("",)),
    ("js", ("package.json",), ("",)),
    ("python", ("pyproject.toml", "setup.py", "requirements.txt"), ("",)),
    ("csharp", ("*.csproj", "*.sln"), ("",)),
)  # guidelines.py: language slug -> (file name patterns, repo subfolders searched, top level only); "" = the repo root
LANG_EXTENSIONS = (
    ("cpp", (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp")),
    ("rust", (".rs",)),
    ("typescript", (".ts", ".tsx")),
    ("js", (".js", ".jsx", ".mjs", ".cjs")),
    ("python", (".py",)),
    ("csharp", (".cs",)),
    ("css", (".css", ".scss", ".sass", ".less")),
)  # guidelines.py digest: language slug -> changed file extensions that select its <lang>.md
GUIDELINES_EXT = ".md"  # guidelines.py digest: one file per language and base.md, all in GUIDELINES_DIR
BASE_GUIDELINE = "base.md"  # guidelines.py digest: the guideline file that applies to every change
GUIDELINES_DIGEST_MAX_LINES = 60  # guidelines.py digest: most lines digest() returns, pointers included
GUIDELINES_KEY = "guidelines"  # pipeline.json key: language slug -> guideline file name, overrides "<lang>.md" in guidelines.served
GUIDELINES_NOTE = " Guidelines for the files this task predicts (read before editing): {files}."  # briefs.py guidelines_note: the dev and review brief sentence
VIBE_CLAUDE_ONLY_TOOLS = ("Task", "TodoWrite", "Agent", "WebFetch")  # vibe_prompt.py: Claude-only tools; an agent-file line naming one is not sent to vibe
TOOL_PROBE_TIMEOUT_S = 30  # prepare_repo.py: one `<python> -c "import pytest"` probe
SHELL_KEYWORDS = frozenset(
    {"if", "then", "elif", "else", "fi", "for", "while", "until", "do", "done", "case", "esac", "in", "function", "select", "time", "!", "{", "}", "(", ")"}
)  # prepare_checks.py: shell words that are not a program to look for on PATH
SHELL_BUILTINS = frozenset(
    {
        "cd",
        "export",
        "set",
        "unset",
        "test",
        "[",
        "[[",
        "source",
        ".",
        "echo",
        "true",
        "false",
        "exit",
        "exec",
        "eval",
        "pushd",
        "popd",
        ":",
        "read",
        "ulimit",
        "umask",
        "alias",
        "type",
        "command",
        "wait",
        "trap",
        "return",
    }
)  # prepare_repo.py toolchain check: first words that need no binary on PATH
PYTHON_MODULE_PROBES = ("pytest",)  # prepare_repo.py: `<python> -m <module>` in a gate -> that interpreter must import the module
PATH_HINT = "put it on the driver's PATH (install it there, or `export PATH=<its folder>:$PATH` before starting the driver)"  # prepare_repo.py: how to fix a missing tool
PREREVIEW_SKIP_REVIEWER, PREREVIEW_SKIP_ASK = "reviewer", "ask_main"  # values of the `prereview_skip` setting
ENV_PREREVIEW_SKIP = "PIPELINE_PREREVIEW_SKIP"  # env override of `prereview_skip`
PREREVIEW_FREE_ROUNDS = 2  # pre-review FAILs per task that go back to the dev without costing a dev try; after that the paid reviewer runs
CHANGELOG_DIFF_FLAG = "--unified=0"  # git diff flag of the PR body changelog read: changed lines only, no context lines
GATE_FREE_ROUNDS = 2  # task gate runs per task that may go red and back to the dev without costing a dev try; the next red goes to one Sonnet dev run, a red after that to the lead
HAIKU_DEV_TRIES = 2  # Haiku dev runs per task before the dev moves to Sonnet
SESSION_TIMEOUT_S = 1800.0  # one headless session (env WAVE_TIMEOUT overrides)
GIT_LONG_TIMEOUT_S = 120  # one git call that may merge or check out (pipeline/worktree.py)
GIT_SAFE_DIR = "*"  # the one safe.directory value, as git -c args and as env below
GIT_SAFE_DIR_ARGS = ("-c", f"safe.directory={GIT_SAFE_DIR}")  # repos may be owned by another uid (GIT_SAFE_ENV is the same setting for the environment)
GIT_TIMEOUT_S = 60  # one git call of the pipeline (plan_check.py, pr_mode.py, qualityrun.py use it)
CODESRV_REPLY_TIMEOUT_S = float(
    os.environ.get("CODESRV_REPLY_TIMEOUT", "300")
)  # local.py find|index waits this long for the warm server, then restarts it once and falls back to in-process
CODESRV_REQUEST_LIMIT_S = float(
    os.environ.get("CODESRV_REQUEST_LIMIT", "600")
)  # server watchdog: a request running longer ends the server (the next call starts a fresh one)
CHECKOUT_LOCK = "checkout.lock"  # per main checkout (all stages on it): in its git dir, or in WORK_DIR when not a git checkout
PLAN_RUN_LOCK = "plan_run.lock"  # per repo, in WORK_DIR: one cs-plan run at a time (plan_run_lock); the run holds it and writes its pid and feature
STAGE_LOCK = "wave.lock"  # per stage, in its WORK_DIR folder: the driver holds it (flock) and writes its pid; wt.py merge reads the pid
LOCK_RETRY_MAX = 5  # cli_wave.take_lock: how many times a driver retries the flock while a probe (other_driver) holds it shared for a moment
LOCK_RETRY_S = 0.05  # cli_wave.take_lock: seconds between those retries
INDEX_TIMEOUT_S = 900.0  # one `local.py index` run of index_step (ORCH_SCRIPT_TIMEOUT overrides)
CI_EMPTY_POLLS = 3  # fallback CI wait: reads that may return no run (not registered yet) before "no checks" is believed, when the repo has workflows
CI_RUNS_LIMIT = 50  # fallback CI wait: workflow runs read per commit
CI_DENIED_MSG = "Resource not accessible by personal access token"  # gh stderr when the token cannot read check runs (fine-grained tokens have no checks:read)
GATE_GROUP_MAX_WORKERS = 4  # final_check: commands of one `parallel` group that run at the same time; a bigger group runs in waves
GATE_WATCH_MAX_ENTRIES = 5000  # audit/gatewatch.py: files recorded per snapshot of a `gate_watch` folder (a bigger folder is cut and the report says so)
GATE_WATCH_GREP_FILES = 50  # audit/gatewatch.py: most files that name a changed path that are read to say which path they name
GATE_WATCH_FILE_BYTES = 200_000  # audit/gatewatch.py: bytes read of each such file
GATE_WATCH_SHOW = 10  # audit/gatewatch.py: changed paths one gate report lists
GATE_ENV_NAMES = ("TZ", "TMPDIR", "HOME", "PATH")  # a red task gate report lists these environment variables ...
GATE_ENV_PREFIXES = ("GIT_", "WT_")  # ... and every variable that starts with one of these (plus the names in the project's `test_env`)
SCRIPT_TIMEOUT_S = 1800.0  # one no-model script step (audit_run, final_check, ux_run ...): killed after this
HEARTBEAT_S = 60.0  # seconds between the heartbeat lines a running no-model script step prints to stderr (driver.run_script); the start and result lines are always printed
AGENT_TOOL_TIMEOUT_S = 600  # the agent Bash tool kills a command after this (Claude Code maximum, 600000 ms)
GATE_TIMEOUT_S = AGENT_TOOL_TIMEOUT_S - 60  # qrun and testrun kill a gate after this: below AGENT_TOOL_TIMEOUT_S, so the agent gets the output line
# overload_wait: a gate timeout is the host's fault above this 5-minute load per CPU (a hung test adds about one process, so it stays below)
OVERLOAD_LOAD_PER_CPU = 1.5
OVERLOAD_WAITS_S = (1800, 3600)  # overload_wait: the waits before each rerun of an overload timeout; after the last one the run stops
OVERLOAD_GAVE_UP = "wave: host overloaded: still timed out after every wait; free the host, then retry"  # the line after the BLOCKED verdict
OVERLOAD_POLL_S = 5.0  # overload_wait: a wait sleeps in slices of this many seconds, so a driver stop ends it
# overload_wait: the exact lines a producer prints for a run stopped at its time limit, never a quote of them in test output
# whole outputs: the driver's limit (step, acceptance step), review_checks related tests, acceptance_step (BLOCKED only with no real red)
OVERLOAD_OUTPUT_RES = (
    r"\AVERDICT: FAIL\nwave: script timed out after \d+s: ",
    r"\AVERDICT: BLOCKED\nwave: timed out, not verified: \d+s limit: ",
    r"\AVERDICT: FAIL\nrelated tests [^\n]* did not finish in `[^\n]*`: `[^\n]*` ran past \d+ s and was stopped(?:\n|\Z)",
    r"\AVERDICT: BLOCKED\n(?:[^\n]*\n)*?- timed out, not verified exit -?\d+: `",
)
OVERLOAD_REPORT_COUNT_RE = r"(?m)^(\d+) of (\d+) commands passed$"  # final_check.report: its count line
OVERLOAD_REPORT_RED_RE = r"(?m)^(?:gate [^\n]+: FAILED|FAIL) \(\d+s\) [^\n]*$"  # final_check.report: the header of one red command
# the line right under a red header of a timed-out command (qrun's summary, or the backstop of final_check)
OVERLOAD_REPORT_TIMEOUT_RE = r"(?m)\n  (?:FAIL exit 124 \(log: [^\n]*\)|timed out after [\d.]+s \(ORCH_SCRIPT_TIMEOUT\))$"
OVERLOAD_LINE_RED_RE = r"(?m)^`[^\n]*` (?:exited \d+|could not run|cannot run)[^\n]*$"  # testrun: the header of a red Test line
OVERLOAD_LINE_TIMEOUT_RE = r"` (?:exited 124:|could not run: Command [^\n]* timed out after [\d.]+ seconds)$"  # that header for a timeout
TEST_DRAIN_S = 5  # plan_testrun: after a killed Test line, wait this long for the output pipes: a child that left the process group may hold them open
TEST_TIMEOUT_EXIT = 124  # exit of a Test or Dry run line the step time limit killed (plan_dryrun.run_timed; the timeout(1) convention)
MUTATION_GATE_TIMEOUT_S = 300  # qrun kills one gate run of a reviewer mutation check (ENV_GATE_KIND=mutation) after this: a mutation run is one test, not the full gate; never above GATE_TIMEOUT_S
GIT_NETWORK_TIMEOUT_S = 300  # one git push / fetch (pipeline/pr_ops.py)
GIT_QUICK_TIMEOUT_S = 30  # one cheap git read (configuration.gitbranch._git_out, audit_run rev-parse)
LOCAL_FIND_TIMEOUT_S = 120  # one `local.py find` call of the brief builder
ACCEPTANCE_STEP = "acceptance"  # driver step id: runs the Plan.md `- cmd:` lines in a fresh worktree of the stage branch (pipeline/acceptance.py)
ACCEPTANCE_REVIEW_FILE = "manual-review.md"  # written by the acceptance reviewer agent to .work/<stage>/reports/: one `MANUAL n: ...` line per item
ACCEPTANCE_REVIEW_AGENT = "reviewer"  # agent that checks the MANUAL items
ACCEPTANCE_FILE = "acceptance.md"  # written to .work/<stage>/: one line per checklist item
ACCEPTANCE_CMD_TIMEOUT_S = 900  # one acceptance command (qrun kills its process group at this limit)
ACCEPTANCE_TAIL_LINES = 3  # last output lines kept per command in acceptance.md
ACCEPTANCE_TIMING_FLAG_KEY = "acceptance_timing_flag"  # pipeline.json: flag appended to the project test command in the acceptance command lines
ACCEPTANCE_TIMINGS_LOG = "acceptance-timings-{n}.log"  # full output of each flagged acceptance command, in the stage reports folder
RETRO_DIR = "retro"  # under .work/<stage>/: the retro inputs the pipeline writes (pipeline/slow_suite.py)
SLOW_SUITE_FILE = "slow-suite.jsonl"  # .work/<stage>/retro/: one row per acceptance command that hit ACCEPTANCE_CMD_TIMEOUT_S
SLOW_SUITE_KIND = "slow-suite"  # `kind` of a row of SLOW_SUITE_FILE
ACCEPTANCE_CMD_TAG, ACCEPTANCE_EYES_TAG = "cmd:", "eyes:"  # tags of a Plan.md checklist line
ACCEPTANCE_PROSE_WORDS = frozenset(
    {
        "the",
        "a",
        "an",
        "is",
        "are",
        "should",
        "must",
        "will",
        "shall",
        "does",
        "has",
        "have",
        "passes",
        "pass",
        "works",
        "shows",
        "contains",
        "exists",
        "that",
        "with",
        "all",
    }
)  # sentence words: a checklist `cmd:` with two of them reads as a sentence
ACCEPTANCE_PROSE_OPENERS = ACCEPTANCE_PROSE_WORDS | {
    "verify",
    "ensure",
    "confirm",
    "every",
    "no",
    "check",
}  # a checklist `cmd:` starting with one of these reads as a sentence
ACCEPTANCE_MANUAL = "MANUAL"  # acceptance.md status of an `eyes:` line (not run)
# an `eyes:` text the script counts rows for, whole item: `path` has N rows | has at least N rows (acceptance_rows.count_row_items)
ROW_COUNT_EYES_RE = re.compile(r"`(?P<path>[^`\s]+\.(?i:md|csv|jsonl))` has (?P<at_least>at least )?(?P<rows>\d{1,9}) rows?\.?")
LONG_CMD_TIMEOUT_S = 900  # one long command: done_when check, ux screenshots, extra-tool run, localdev test run
SLOT_TIMEOUT_S = 3600  # wait for a local-model queue slot (search/localq.py)
TRIGGER_ESCALATION_PCT = 25  # triggers.py: more of the tasks escalated to Sonnet than this share (percent) is a retro trigger
TRIGGER_FIX_SHARE_PCT = 20  # triggers.py: more fix tasks than this share (percent) of the base tasks is a retro trigger
WAVE_UNLIMITED = 10**6  # cli_wave dry loop: stand-in for "no --max-dispatches / --max-waves"
WAVE_STEP_CAP = 500  # cli_wave dry loop: steps before it stops whatever the plan does
JOB_DIFF_MAX_CHARS = 14000  # a job's diff handed to a reviewer is cut at this many characters
LINK_WRITE_SHOWN = 5  # files named in an outside-write note
LINK_WRITE_PATCH = "linkwrite-{task}-{stamp}-{repo}.patch"  # the reverted outside write, kept in the stage's work folder (one per repo; a retry never overwrites an earlier one)
ADD_REPO_CMD = (
    "{tool} add-repo --stage {stage} --task {task} --dir {dir} --repo"  # the command a dev runs to get a real worktree of a nested repo; the repo is appended
)
LINK_BASE_FILE = "linkbase.json"  # per job (next to .branch): the state of the linked main repos when the dev started
LINK_GIT_MERGE_FILES = ("MERGE_HEAD", "SQUASH_MSG")  # a repo with one of these in its git dir is mid-merge: its staged changes are not a dev's write
MAIN_BASE_FILE = "mainbase.json"  # per job (next to .branch): the dirty state of the main checkout when the dev started
MAIN_GUARD_IGNORE = (
    ".wt",
    WORK_DIR,
)  # top-level folders of the main checkout that are the pipeline's own (job worktrees, stage work files), never a dev's write
MAIN_GUARD_IGNORE_GLOBS = (
    "qrun-*.log",
    ".coverage*",
)  # path globs of the main checkout the guard never reports; pipeline.json key main_guard_ignore_globs overrides
MAIN_DIRT_PREFIX = "MAIN-DIRT:"  # first word of the note maincheck.check returns; the driver tells it from a dev's own failure
MAIN_WRITE_NOTE = (
    MAIN_DIRT_PREFIX + " files in the MAIN checkout changed or appeared while this task ran ({files}, +{more} more). "
    "The dev cannot fix this: the lead runs `git -C <main checkout> status`, finds who wrote the paths "
    "(each line shows the path, its mtime and the job start), then `orch.py retry`. It clears by itself once the paths are gone. "
    "A dev's job worktree root is its current directory: it writes there, by paths relative to it or absolute under it, never into the main checkout."
)  # the note maincheck.check returns
MAIN_KEPT_STATE = "Nothing was deleted or reverted."  # appended to MAIN_WRITE_NOTE when no tracked change was reverted
MAIN_REVERTED_STATE = (  # appended when the dev's tracked changes were reverted to HEAD after their diff was saved at {patch}
    "The dev's tracked changes were reverted to HEAD; their diff is saved at {patch} (`git -C <main checkout> apply {patch}` restores them)."
)
MAIN_UNSAVED_STATE = (  # appended when the diff could not be saved: nothing is reverted, so the main checkout keeps the writes
    "Tracked changes were NOT reverted: their diff could not be saved to {patch}, so the main checkout keeps them."
)
MAIN_REVERT_KEY = "main_guard_revert"  # pipeline.json key: false keeps the dev's tracked main-checkout writes (named only, nothing reverted)
MAIN_REVERT_DEFAULT = True  # the guard reverts the dev's tracked main-checkout writes after saving them to a patch
MAIN_WRITE_PATCH = (
    "mainwrite-{task}-{stamp}.patch"  # the reverted main-checkout write, kept in the stage's work folder (a retry never overwrites an earlier one)
)
MAIN_DIRT_REWORK_NOTE = (  # dev rework line when the rework file holds a MAIN-DIRT note: the dev writes only in its own worktree
    " MAIN-DIRT was reported for this task: the main checkout changed while it ran. Your job worktree root is your current directory "
    "(shown as `.`); write only there, by paths relative to it or absolute under it, never into the main checkout."
)
BASE_FLAKE_PREFIX = "base-flake:"  # report line for a gate failure that is not the task's (red on the stage base too, or green on an unchanged rerun): `base-flake: <failing test ids>`
FAIL_ID_RES = (  # regexes (group 1 = test id) that read the failing test ids out of a gate's output: pytest summary, unittest header, a plain `FAIL name` line
    r"(?m)^FAILED\s+(\S+)",
    r"(?m)^(?:FAIL|ERROR):\s+(\S+(?: \([\w.]+\))?)",
    r"(?m)^FAIL\s+(\S+)",
)
FAIL_IDS_SHOWN = 10  # failing test ids named in a base-flake line
# the test file a red gate's output names; exactly one of them makes the gate a collision candidate (rerun that file alone)
COLLISION_FILE_RE = r"\btest_\w+\.py\b"
PRE_EXISTING_RED = "pre-existing red: <command>"  # what a dev reports for a gate that is red on the base too
LINK_FIX = (
    "If the task needs that repo, run `{add_repo}` (it gives your job worktree a real worktree of it; edit and commit there) and list the files under `Extra files:`; "
    "a gate that is red on the base is not yours: report `" + PRE_EXISTING_RED + "` and finish DONE."
)
LINK_WRITE_NOTE = (
    "FAIL: path outside this task's worktree: you changed tracked files of a nested repo this task does not list ({files}, +{more} more). "
    "Your change was reverted there and kept as a patch: {patch} (`git apply` it in that repo). Do not edit files outside your worktree. " + LINK_FIX
)
LINK_NEW_FILES_NOTE = (
    "FAIL: path outside this task's worktree: new untracked files appeared in a nested repo this task does not list ({files}, +{more} more). "
    "They were left in place. If you created them, remove them (`rm`) after you have made them in your own worktree. " + LINK_FIX
)
LINK_COMMIT_NOTE = (
    "FAIL: path outside this task's worktree: a commit was made in the main copy of a nested repo this task does not list ({repos}). It was left in place for the lead to revert. "
    "Do not run git commands in a linked repo. " + LINK_FIX
)
LINK_UNSAVED_NOTE = (
    "FAIL: path outside this task's worktree: you changed tracked files of a nested repo this task does not list ({files}, +{more} more). "
    "They were left in place because a patch of them could not be saved. Do not edit files outside your worktree. " + LINK_FIX
)
BASE_WHY_BRANCH = "the main checkout is on `{have}`, not the stage branch `{want}`"
BASE_WHY_DIRTY = "the main checkout has uncommitted changes"
CLEAR_WHY_BAD_RC = "exit {rc} (timeout or cannot run) is never cleared"
CLEAR_WHY_NO_CMD = "the stage base has no such command"
CLEAR_WHY_GREEN = "green on the stage base, so the failure is this task's or a collision with a gate run of another task"
GATE_LABELS = {"gates": "gate", "gates_merge": "gates_merge", "gates_final": "gates_final"}  # plan_check: how a pipeline.json gate list names its entries
EV_FORCED_REMOVE = (
    "forced_remove"  # a worktree removed with --force although its refusal check fired; carries no `task` key (the retry ladder reads every event with one)
)
EV_SETUP = "setup"  # metrics.jsonl: one worktree_setup command of a new job worktree (for = task, cmd, rc, seconds); no `task` key (the retry ladder reads every event with one)
FORCED_WHY_MAX = 300  # chars of the refusal text kept in a `forced_remove` event
WHY_MAX = 300  # chars of a reason kept in a retry or override event and in a verdict's why text
EV_MAIN_DIRT_CLEARED = (
    "main_dirt_cleared"  # a BLOCKED run that named main-checkout dirt ran again once the main checkout was clean; `task` and `step` (the BLOCKED run's id)
)
EV_MAIN_RESTORED = "main_restored"  # the main checkout was on another branch at merge time and wt.py switched it back to the stage branch; carries no `task` key (as forced_remove)
PLAN_MAX_PHASES = 99  # highest NN- phase folder number
PLAN_REVIEW_ROUNDS = 1  # plan-reviewer rounds per plan before the plan goes on (each fix pass is followed by a re-review)
PLAN_REVIEW_SMALL_MAX_TASKS = 7  # a one-phase plan with at most this many tasks gets the light review only
PLAN_EXTRA_TASKS_ALLOWED = 10  # tasks the last-phase cover review may add to the plan (GAP-TASKS above this is refused)
PHASE_CONVERT_MIN_TASKS = (
    10  # plan_convert: the smallest phase a converted single-stage plan is cut into; a shorter last phase joins the one before when phase_size allows
)
PLAN_REVIEW_MODEL_LIGHT = MODEL_HAIKU  # plan-reviewer model for the phase plan, the task plan and a small one-phase plan
PLAN_REVIEW_MODEL_HEAVY = MODEL_SONNET  # plan-reviewer model for the last-phase cover review and a big one-phase plan
PLAN_REVIEW_REPORT_FILE = "plan-review.md"  # plan-reviewer report, written into the phase folder
PLAN_REVIEW_GAPS_FILE = "plan-review-gaps.md"  # gaps a plan review left after its fix round, written into the phase folder
PLAN_BACKUP_DIR = "replaced-plan"  # feature folder subdir: each plan-init that replaces root plan files moves them into a new numbered folder here
LOCAL_MAX_TURNS = 25  # localdev agent session turns
EXPLORE_MAX_TURNS = 8  # local-model explore loop (localmodel/agent_files) turns before it must answer; keeps a plan-context build short
LOCAL_MAX_TOKENS = 2500  # localdev model answer cap
LOCAL_GOAL_CHARS = 6000  # localdev: goal text given to the planner prompt
LOCAL_GOAL_SHORT_CHARS = 3000  # localdev: goal text given to the pack prompt
DOC_LINE_MIN_CHARS = 3  # agent_files.describe: a doc or comment line with fewer body chars is not taken as the description
PACK_IDENT_MIN_CHARS = 4  # localdev_pack.goal_identifiers: a goal word shorter than this is not an identifier to search for
PACK_SENTENCE_MIN_WORDS = 6  # localdev_pack._pack_queries: a goal sentence with fewer words is not used as a search query
LOCAL_AGENT_TIMEOUT_S = 1500  # one localdev agent session
GATE_TASK_CHARS = 6000  # escalation gate prompt: the whole task brief
GATE_NOTES_CHARS = 8000  # escalation gate prompt: plan-notes.md (tail cut first)
GATE_RULES_CHARS = 8000  # escalation gate prompt: the repo's AGENTS.md (tail cut first)
GATE_NEWEST_CHARS = 8000  # escalation gate prompt: the newest failure report, the live failure (never cut for the others)
GATE_EARLIER_CHARS = 600  # escalation gate prompt: each earlier failure report; a repeated error stays visible, it is never the deciding line
GATE_ANSWER_TOKENS = 3500  # escalation gate: thinking + answer budget; with the char budgets above (about 32k chars, at most one token each) the prompt fits LOCAL_CONTEXT_TOKENS
GATE_PLAN_ERROR = "plan_error"  # judge kind: the brief contradicts a test, an invariant or itself; the lead edits the task
GATE_KINDS = (GATE_PLAN_ERROR, "missing_fact", "owner_choice", "environment")  # judge answer `kind`; any other value is ignored
PLAN_NOTES_FILE, RULES_FILE = "plan-notes.md", "AGENTS.md"  # files the escalation gate shows the judge (stage/feature dir, repo root)
REPORT_GRACE_S = 60  # a session alive this long after its report got a VERDICT line is hung: kill it
POLL_S = 5
SEARCH_TOOL_NAMES = (
    tuple(dict.fromkeys(cmdnames.names_for(cs_index(), "lp"))) if cs_index() and "lp" in cs_index()["commands"] else ("lp", "local.py")
)  # from the command index (name, script file, aliases); names of the local search tool in a Bash command (alias on the container, script on the host); lp_share.py and retro_numbers.py count both
RETRO_BIG_READ_CHARS = 30_000  # retro session scan: a whole-file Read (no offset/limit) with a result above this is a big read
RETRO_GREP_CMD_NAMES = ("grep", "rg", "egrep")  # retro session scan: command words that count as a grep call
EV_REPORT, EV_DISPATCH, EV_SKIP, EV_SESSION, EV_RETRY = "report", "dispatch", "skip", "session", "retry"  # orch.jsonl / metrics.jsonl event names
MANUAL_RETRY_KEY = "manual"  # retry event field: written by `orch.py retry`, not by an automatic re-run
# session row fields (metrics.jsonl, ev "session"): one name each, written by metrics._add_optional
SESS_ESCALATION_REASON = "escalation_reason"  # why the session escalated
SESS_TURN_CAP = "turn_cap"  # turn cap the session ran under
SESS_CAP_HIT = "cap_hit"  # the session hit its turn cap
SESS_FALLBACK_COST = "fallback_cost"  # cost of a fallback model run
SESS_LP_CALLS = "lp_calls"  # local `lp` search calls in the session
SESS_SEARCH_CALLS = "search_calls"  # search calls of any tool in the session
SESS_TASK_TYPE = "task_type"  # task kind of the session
SESS_VIBE_FAILURE_KIND = "vibe_failure_kind"  # why the vibe run that this claude row reran failed (provider_vibe.failure_kind)
SESS_VIBE_FAILURE_ERROR = "vibe_failure_error"  # first chars of that failure's error text
VIBE_ERROR_KEEP = 300  # chars of a vibe failure error kept in a metrics row or event
SESS_VIBE_REFUSED = "vibe_refused"  # every refused call of the failed vibe run as {tool, command, why}, in full (no VIBE_ERROR_KEEP cut)
VIBE_LOG_TEXT_MAX = 4000  # chars of a command or refusal reason kept in the vibe logs: a safety cap far above any real command
VIBE_REFUSAL_LOG = "vibe-refusals.jsonl"  # the refused calls of the failed vibe runs of a stage, one JSON line per call with its dispatch id; in the stage folder, kept after the run's home is removed (driver._count_fallback)
SESS_VIBE_FAILURE_SECONDS = "vibe_failure_seconds"  # wall seconds the failed vibe run took
SESS_VIBE_CAP_S = "vibe_cap_s"  # the kill cap the vibe run ran under (vibe session rows)
SESS_VIBE_STOPPED = "vibe_stopped"  # stopped reason of a vibe run that was not a clean failure (time_limit)
SESS_DENIAL_COUNT = "denial_count"  # every refused tool call of a vibe run (the `denied` list keeps only the first five)
# Haiku context fill (no local model): model and turn cap, read from env HAIKU_CONTEXT_MODEL / HAIKU_CONTEXT_TURNS
HAIKU_CONTEXT_MODEL = os.environ.get("HAIKU_CONTEXT_MODEL", MODEL_HAIKU)  # model of the prepared-context fill when no local model is available
HAIKU_CONTEXT_TURNS = int(os.environ.get("HAIKU_CONTEXT_TURNS", "6"))  # turn cap of that fill; its failure leaves the context part out
CONTEXT_FALLBACK_MODEL = MODEL_HAIKU  # audit context "Related, unchanged" when the local model is down: one headless session on this model
CONTEXT_FALLBACK_TURNS = 6  # turn cap of that session; its failure leaves the section at the RELATED_DOWN line
CONTEXT_FALLBACK_FILES = (
    8  # Haiku plan-context fill: files per part (the files the request names; the files the lp find hits name) whose lp outline the fill gets
)
CONTEXT_FALLBACK_CHARS = 6000  # Haiku plan-context fill: size cap of the whole prompt; the request keeps at most a third of it, so the lp part is never cut out
CONTEXT_FALLBACK_FIND_CHARS = 400  # Haiku plan-context fill: request chars sent as the `lp find` query
CONTEXT_FALLBACK_FIND_S = 90  # Haiku plan-context fill: timeout of the `lp find` search
GATE_KIND_TASK, GATE_KIND_MERGE, GATE_KIND_FULL = (
    "task",
    "merge",
    "full",
)  # `kind` of a gate_cmd record: the task gates, a wave merge, the final full gate (final_check --stage)
GATE_LEVEL_UNIT, GATE_LEVEL_MERGE, GATE_LEVEL_FULL = (
    "unit",
    "merge",
    "full",
)  # gate time levels: the gate_time_warn_s keys, and the groups of the retro gate stats (gate_stats.py)
GATE_STATS_P90 = 0.9  # fraction of the real runs of a gate level at or under the p90 time of the retro gate stats (nearest rank)
GATE_MODE_FLAG_RE = r"(?<![\w-])--[a-z][a-z-]*(?![\w-])"  # one mode flag of a gate command or script header: a --word token
GATE_MODE_FULL = "full"  # gate mode of a command or script that names no mode flag
HEADER_LINES_MAX = 10  # first lines of a script scanned for the modes its header lists
EV_GATE_CMD = "gate_cmd"  # metrics.jsonl: one record per gate command run by the task gates or a wave merge (gate name, exit code, seconds)
EV_RETRY_REFRESH = "retry_refresh"  # orch.jsonl: `retry` rebased the job branch (or dropped leftovers); no verdict, so history() must not end on it
EV_PROVIDER_FALLBACK = "provider_fallback"  # orch.jsonl: a session of a non-claude provider failed cleanly and reran on claude (provider, role, dispatch); the retro counts them per provider
EV_SESSION_END = "session_end"  # orch.jsonl: a dispatch's session ended with no report (id, reason: the stop, the wall or turn cap, the claude exit code)
SESSION_TIMEOUT_RESULT = "wave: session timeout"  # result of a claude run killed at its wall cap; session_end reason maps it
CLAUDE_RC_PREFIX = "wave: claude rc="  # result of a claude run that exited non-zero; the exit code follows the prefix
SESSION_END_STOPPED = "driver stopped"  # session_end reason: the driver stopped while the session ran
SESSION_END_STOPPED_BY = "driver stopped by {}"  # the same reason once the stop signal is known (its name and number fill the braces)
SESSION_END_WALL_CAP = "wall cap"  # session_end reason: the session hit its wall-clock cap
SESSION_END_TURN_CAP = "turn cap {}"  # session_end reason: the session hit its turn cap (the cap value fills the braces)
SESSION_END_UNKNOWN = "unknown"  # session_end reason as cmd_next names it when the stage log has no session_end event for the dispatch
SESSION_END_EXIT_CODE = "exit code {}"  # session_end reason: claude exited non-zero (the exit code fills the braces)
LEAD_EV = "lead"  # metrics.jsonl event of one lead session of a stage (not a "session" row, so session totals stay the agents' sum)
LEAD_AGENT_EV = "lead-agent"  # metrics.jsonl event of one agent a lead session spawned (subagents/ log) inside the stage window
LEAD_AGENT_UNMATCHED_EV = "lead-agent-unmatched"  # metrics.jsonl event: how many such logs could not be tied to the stage (partly outside its window)
DIGEST_TOTAL_RE = r"\((\d+) sessions, \$([\d.]+)\)"  # header of retro-digest.md written by ops_steps.digest
LIMIT_TEXT_MAX = 300  # a usage-limit notice is a short line; longer text is an agent talking about limits, never a notice
LIMIT_MARGIN_S = 120  # wait this long after the printed reset time before running the session again
LIMIT_FALLBACK_S = 900  # no parsable reset time: wait this long, then try again
LIMIT_RECHECK_S = 900  # a usage-limit wait runs in slices of this many seconds; the session re-reads the clock after each slice (tool setting limit_recheck_s)
LIMIT_WAIT_MAX_S = 8 * 3600  # total waiting per session; beyond this the limit notice stays the result (the run then stops as before)
LIMIT_PROBE_TIMEOUT_S = 120  # the probe of a usage-limit wait (claude.limit_probe): one short claude run that must answer within this many seconds (tool setting limit_probe_timeout_s)
LIMIT_PROBE_PROMPT = "Reply with the word ok."  # the probe's prompt: a one-turn claude run without tools (tool setting limit_probe_prompt)
QRUN_LOG_MAX_AGE_S = int(os.environ.get("QRUN_LOG_MAX_AGE_S", str(7 * 24 * 3600)))  # qrun-*.log older than this may be pruned by the next qrun run ...
QRUN_LOG_MIN_KEEP = int(os.environ.get("QRUN_LOG_MIN_KEEP", "20"))  # ... but only while at least this many newer logs remain (a minimum, no cap)
QRUN_LOG_MAX_COUNT = 100  # at most this many qrun-*.log files stay in the temp dir, fresh or not (a cap, not a floor)
QRUN_TAP_EXCERPT_LINES = 8  # lines kept of one failing TAP test, its `not ok` line included (qrun_parts node excerpts)
RETRO_ASK_CAUSE_CHARS = 60  # feature_retro: chars of an ask_main message (task id and file paths removed) that name its cause when stops are counted
QRUN_ENV = {
    "PYTHONDONTWRITEBYTECODE": "1"
}  # env every qrun command gets before the project's `test_env` (which may override it): a Python test run leaves no untracked `__pycache__` that the dirty-tree preflight would stop on
QRUN_TMP_PREFIX = "qrun-tmp-"  # each qrun command gets its own TMPDIR with this prefix, removed when the command ends (parallel tasks share /tmp; a project temp-leak guard would blame one task for the other's dirs)
# dir the qrun TMPDIR is created in when it exists and is writable; a long parent TMPDIR would break AF_UNIX socket paths (sockets need short paths)
QRUN_TMP_BASE = os.environ.get("QRUN_TMP_BASE", "/tmp")  # noqa: S108  # only the parent of a private mkdtemp dir  # nosec B108 - only the parent of a private mkdtemp dir
QRUN_TMP_MAX_PATH = int(
    os.environ.get("QRUN_TMP_MAX_PATH", "60")
)  # bytes: a qrun TMPDIR path longer than this is not used; the tempfile default is used instead
TMP_MIN_FREE_MB = 512  # MB: preflight refuses to start when the temp volume (QRUN_TMP_BASE or the system temp dir) has less free than this
GITHUB_HOSTS = ("github.com",)  # PR-flow hosts (pr_mode.py); `github_hosts` in pipeline.json overrides, [] = check off
GIT_MIN_VERSION = (2, 38)  # `git merge-tree --write-tree` (pipeline/pr_base.py `landed`) needs it
PUSH_ERR_HEAD = 200  # chars from the start of a failed push's output kept in the Blocked message (pipeline/pr_ops.py) ...
PUSH_ERR_TAIL = 600  # ... and from its end
DIRTY_PATHS_SHOWN = 8  # paths of a dirty tree named in a Blocked message (worktree_marks, worktree_merge); the rest counted as "+N more"
SCRIPT_OUTPUT_MAX = 3000  # chars of a script step's output kept in its report (the VERDICT first line is always kept)
MAX_PARALLEL_TASKS_KEY = "max_parallel_tasks"  # project setting (pipeline.json) that caps how many tasks run at once
MAX_PARALLEL_TASKS_DEFAULT = 6  # tasks running at once when the project setting is absent
LANDING_STEPS = ("local-merge", "master-merged")  # step ids that land the stage branch on master; no wave or task step runs after one of them
STALE_REPORT_NOTE = (
    " First compare the failing report's head (the commit it names, or its timestamp) with the stage branch HEAD now:"
    " when the stage moved on since the report, the report is old, so plan nothing and request a rerun with `{retry}`, then reply DONE, not BLOCKED."
)
STALE_RETRY_STEP = "final-test"  # the step a stale failing report is rerun by

# gate report tails (audit/gate_tail.py): a FAIL or FAILED word marks a failing test line; coverage tool warnings are noise in a report
GATE_FAIL_RE = r"\bFAIL(?:ED)?\b"
GATE_WARN_RES = (r"isn't a coverage data file", r"no such table: coverage_schema")

# plan check network need (plan_check_network): a Type: code task whose Done or Test matches this needs a registry or docs-site lookup
NETWORK_TRIGGER_RE = r"\bnpm view\b|\bpip index\b|\b(?:curl|wget)\b.*https?://"  # a fetch of a URL, or a package registry query
NETWORK_NEED_PREFIX = "network-need:"  # error prefix of plan_check_network

# audit tools (agent-pipeline/tools/audit): output caps, parser thresholds and exit codes
AUDIT_FOOTER_LIST_MAX = 30  # changed files named in the audit context footer before "(+N)"
AUDIT_QUOTED_TOKEN_MAX_CHARS = 120  # longest single-word quoted token of an audit message that is kept
AUDIT_PRINT_FINDINGS_MAX = 10  # findings printed per tool before "... +N more, see findings.json"
AUDIT_TOOL_FAILED_RC = 2  # audit_run exit code of a tool that is missing or crashed (1 = findings)
COMMAND_NOT_FOUND_RC = 127  # shell exit code of a command that is not on PATH
ESLINT_SEVERITY_ERROR = 2  # eslint JSON severity of an error (1 = warning)
LIZARD_CSV_MIN_COMMAS = 10  # comma count of a lizard CSV row (a line with fewer is not one)
LIZARD_CSV_MIN_FIELDS = 11  # fields of a lizard CSV row: nloc, ccn, ... up to the function name and line
BRIEF_MAX_CHARS = 6000  # brieflint: longest brief text before a warning to move reference text to a file slice
