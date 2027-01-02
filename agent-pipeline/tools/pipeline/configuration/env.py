"""Environment variable names and their defaults, artifact and add-dir agent lists, git safe-directory env."""

from .limits import GIT_SAFE_DIR
from .paths import AGENTS_DIR

# environment variables (names) and their defaults
ENV_CLAUDE_FLAGS = "WAVE_CLAUDE_FLAGS"  # replaces DEFAULT_FLAGS for headless sessions
# REMOVE after one release: name prefix of the generated agent copies of older versions. The guards still hold a copy that is
# installed or loaded in an open session.
HOST_AGENT_PREFIX = "pl-"
ENV_REVIEW_DIR = "PIPELINE_REVIEW_DIR"  # set for the reviewer session only: the one directory it may edit (tools/review_guard.py)
ENV_SCRATCH_DIR = "PIPELINE_SCRATCH_DIR"  # set for every agent session: the stage scratch dir WORK_DIR/<stage>/SCRATCH_DIR (also TMPDIR unless `env` of pipeline.json sets it); review_guard lets the reviewer write there
ENV_EDGE_REASONS = (
    "PIPELINE_EDGE_REASONS"  # set for a planner session whose brief asks for a reason per depends edge: its own plan checks judge the edges (plan_edges)
)
ENV_REPORT_FILE = "PIPELINE_REPORT_FILE"  # set for every dispatched agent session: the absolute path of its report file, the only one cs_report.py then writes; the vibe pre_tool guard lets that one path be written outside the worktree
ENV_REPORT_STEP = "PIPELINE_REPORT_STEP"  # the step of the report (`audit-exam-L7`): picks the readers of an examiner report
ENV_REPORT_FILES = "PIPELINE_REPORT_FILES"  # fixer and plan review: the reports of the session, an os.pathsep list (report_input.py)
ENV_PLAN_FOLDER = "PIPELINE_PLAN_FOLDER"  # set for an architect session: the folder of the plan it writes; a sandboxed session may change the plan files there
ENV_OUTPUT_FILES = "PIPELINE_OUTPUT_FILES"  # set for a dev session: os.pathsep list of the work-folder files its task's Outputs line names; the vibe pre_tool guard lets those exact paths be written outside the worktree (protected names refused)
ENV_AGENT_KIND = "PIPELINE_AGENT_KIND"  # set for every agent session: its dispatch agent name (denial_log.py records it per denial)
ENV_DENIAL_SESSION = (
    "PIPELINE_DENIAL_SESSION"  # set for every agent session: a token unique to it (denial_log.py stamps it on each row; session_of reads only its own rows)
)
ENV_GUARD_WORKTREE = "PIPELINE_GUARD_WORKTREE"  # set for a dev session: its job worktree root, the one tree its writes may go to (tools/write_guard.py)
ENV_GUARD_MAIN = "PIPELINE_GUARD_MAIN"  # set for a dev session: the main checkout root, which write_guard denies (unless under ENV_GUARD_ALLOW)
ENV_GUARD_ALLOW = "PIPELINE_GUARD_ALLOW"  # os.pathsep list: extra dirs under the main checkout that write_guard allows
ENV_GUARD_JOB = "PIPELINE_GUARD_JOB"  # the job name (stage/task) write_guard puts in each log line, so MAIN-DIRT can name the writer
ENV_GUARD_LOG = "PIPELINE_GUARD_LOG"  # JSONL file write_guard appends {ts,job,tool,path} to for each denied main-checkout write
GUARD_LOG_FILE = "write-guard.jsonl"  # default name of the guard log inside the job scratch dir
GUARD_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")  # tool names write_guard checks (file-writing tools of the dev session)
WORKTREE_CWD_AGENTS = ("dev",)  # the roles whose session cwd is the job worktree (only dev changes)
NO_REVIEW_ROOT = "/nonexistent/review-root"  # ENV_REVIEW_DIR value when the reviewer has no job worktree: every edit is denied
ENV_TIMEOUT = "WAVE_TIMEOUT"  # seconds per headless session
ENV_SCRIPT_TIMEOUT = "ORCH_SCRIPT_TIMEOUT"  # seconds per no-model script step (SCRIPT_TIMEOUT_S default)
ENV_DRIVER_RUN = "PIPELINE_DRIVER_RUN"  # set by wave.py: no agent tool waits on its commands, so they run to the script ceiling, not GATE_TIMEOUT_S
ENV_AGENT_SESSION = "PIPELINE_AGENT_SESSION"  # set (value AGENT_SESSION_ON) for every agent session: a run or plan an agent starts sends no message
AGENT_SESSION_ON = "1"  # ENV_AGENT_SESSION value
ENV_SLOW_LOG = "PIPELINE_SLOW_LOG"  # set per script step: the slow-suite log a command that passed after more than GATE_TIMEOUT_S is added to
ENV_SLOW_STEP = "PIPELINE_SLOW_STEP"  # the step id written in that row
# script steps that run test or gate commands
GATE_STEP_SCRIPTS = (
    "testrun.py",
    "taskgates.py",
    "steps_verify.py",
    "plan_fix_check.py",
    "review_checks.py",
    "merge_wave.py",
    "final_check.py",
    "acceptance_step.py",
    "pr_steps.py",
)
TOOL_ENV_PREFIX = "CS_"  # env override of a tool setting = this prefix + the setting name, e.g. CS_SLOW_PASS_WARN_S
# the tool settings that say how long or how wide a run may go: util.limit_env carries them into a folder with no pipeline.json (a job worktree)
LIMIT_SETTINGS = (
    "SCRIPT_TIMEOUT_S",
    "SLOW_PASS_WARN_S",
    "ACCEPTANCE_TIMEOUT_S",
    "LONG_CMD_TIMEOUT_S",
    "PR_GATE_TIMEOUT_S",
    "MUTATION_GATE_TIMEOUT_S",
    "SESSION_TIMEOUT_S",
    "GATE_GROUP_MAX_WORKERS",
)
# script step -> the tool setting that limits each of its commands, where that is not script_timeout_s: the step limit must hold it too
STEP_COMMAND_LIMITS = {
    "acceptance_step.py": "ACCEPTANCE_TIMEOUT_S",
    "pr_steps.py": "PR_GATE_TIMEOUT_S",
    "ux_run.py": "LONG_CMD_TIMEOUT_S",
    "ui_shots.py": "LONG_CMD_TIMEOUT_S",
}
UX_RUN_SCRIPT = "ux_run.py"  # the step that builds and serves the app before its long command
UX_BUILD_TIMEOUT_S = 900.0  # its build command (env ORCH_SCRIPT_TIMEOUT overrides)
AGENT_CAP_NAME = "fixed cap of a command outside a driver run"  # GATE_TIMEOUT_S; no setting raises it: the agent tool kills a command soon after
# env a driver step adds to its commands or sessions; a test run drops it (ptest.py, tests/conftest.py): tests assert the defaults. Without this the report
# files of a fixer session once turned a test red, and the fixer then ran each test behind `env -u`, a form that the guard refuses.
DRIVER_STEP_ENV = (
    ENV_DRIVER_RUN,
    ENV_AGENT_SESSION,
    ENV_SLOW_LOG,
    ENV_SLOW_STEP,
    ENV_REPORT_FILE,
    ENV_REPORT_FILES,
    *(TOOL_ENV_PREFIX + name for name in LIMIT_SETTINGS),
)
GATE_STEP_CEILINGS = 8  # their step limit, in script ceilings: each command has its own ceiling, so the step limit must hold several of them
ENV_NO_INDEX = "ORCH_NO_INDEX"  # set: skip the post-merge index refresh
ENV_ACCEPT_ROOT = (
    "ORCH_ACCEPT_ROOT"  # set by acceptance for each check: the acceptance worktree, the root qrun's test_env values resolve against (the gate has no such var)
)
ENV_QRUN_NO_RECORD = "QRUN_NO_RECORD"  # set: qrun writes no gate-run record (pipeline/gate_record.py)
ENV_GATED = "ORCH_GATED"  # comma list of agents the lead may only start after approval
ENV_GATE_KIND = "PIPELINE_GATE_KIND"  # set for the reviewer session only: GATE_KIND_MUTATION; qrun then uses MUTATION_GATE_TIMEOUT_S
ENV_GATE_RUN = "PIPELINE_GATE_RUN"  # the id of one gate run of a driver step (gate_keep.step_env); the gate-run record keeps it
GATE_KIND_MUTATION = "mutation"  # ENV_GATE_KIND value of a reviewer mutation check
ENV_AGENTS_DIR = "ORCH_AGENTS_DIR"
ENV_MAX_DISPATCH = "ORCH_MAX_DISPATCH"
ENV_MAX_OPUS = "ORCH_MAX_OPUS"
ENV_NO_CONTEXT = "PLAN_NO_CONTEXT"  # set (tests): the planner writes no plan-context.md
ENV_RUN_NOTICE = "PIPELINE_RUN_NOTICE"  # env var that names the run notice marker of a process that reports a run: its pid and start time
ENV_OVERRIDES = "PIPELINE_OVERRIDES"  # a JSON object overlaid last on project(): per-run settings, after pipeline.json and LOCAL_CONFIG_FILE
LOCAL_CONFIG_FILE = "pipeline.local.json"  # git-ignored <workspace> overrides, overlaid on pipeline.json (project.py); never tracked
ENV_LEAD_LOG = "PIPELINE_LEAD_LOG"  # lead transcript file(s) or folder(s), os.pathsep separated: the feature retro adds the lead's cost lines
ENV_FIXER_CHILD = "PIPELINE_FIXER_CHILD"  # set (value FIXER_CHILD_ON) for the driver child the fixer launch starts: that child runs no fixer of its own
FIXER_CHILD_ON = "1"  # ENV_FIXER_CHILD value
ENV_NO_LEADS = "PIPELINE_NO_LEADS"  # set (tests): skip the mandatory first code search
ENV_ARTIFACT = "CLAUDE_CODE_ARTIFACT"  # headless sessions get the Artifact tool only with this set; set for ARTIFACT_AGENTS only
ARTIFACT_ON = "1"  # ENV_ARTIFACT value
ARTIFACT_AGENTS = ("publisher",)  # the only sessions that publish artifacts
ARTIFACT_ALLOW_FLAGS = (
    "--allowedTools",
    "Artifact",
)  # headless publisher only: the Artifact tool is allowed without a prompt (its "replacing" approval cannot be answered headless); inserted before the prompt's `--`
ADD_DIR_AGENTS = (
    "architect",
    "arch-auditor",
    "sec-auditor",
    "freshness-auditor",
    "scout",
    "researcher",
)  # the read-only roles that get ADD_DIR_FLAG; never dev, reviewer, merger, ops, publisher, web-tester, ux-reviewer, docs-writer
SCRATCH_ADD_AGENTS = (
    "dev",
    "reviewer",
)  # the roles that get ADD_DIR_FLAG for SCRATCH_ADD_DIR only (owner decision 2026-11-17: `ls /tmp` style reads were denied 309 times in 5 days); they never get the project root
SCRATCH_ADD_DIR = "/tmp"  # noqa: S108  # nosec B108  # KEEP: a read permission for the container scratch space, not a file the pipeline creates; the one extra dir SCRATCH_ADD_AGENTS may read
ADD_DIR_FLAG = "--add-dir"  # lets the session cd and read below the project root, outside its cwd; inserted before the prompt's `--`
SESSION_ID_FLAG = "--session-id"  # claude option: the id of the new session, so its transcript is found whatever ends it
SYSTEM_FLAG = "--append-system-prompt"  # claude option: text added to the system prompt
ENV_PROJECT_ROOT = "PIPELINE_PROJECT_ROOT"  # project dir the driver was started with; default DEFAULT_WORKSPACE
ENV_TEST_WORKERS = "PIPELINE_TEST_WORKERS"  # test worker count of ptest (--jobs default, lowered to it when positive); gate_workers.env builds its value; driver run_slots sets it for every step it starts (pipeline/gate_workers.py)
PYTEST_XDIST_WORKERS_ENV = "PYTEST_XDIST_AUTO_NUM_WORKERS"  # pytest-xdist worker count; same value as ENV_TEST_WORKERS from gate_workers.env; driver run_slots sets it for every step it starts
TEST_WORKER_ENV_NAMES = (ENV_TEST_WORKERS, PYTEST_XDIST_WORKERS_ENV)  # every env name that caps the test workers of one step
DEFAULT_GATED = "publisher"
DEFAULT_AGENTS_DIR = AGENTS_DIR
DEFAULT_MAX_OPUS = 3
GIT_SAFE_ENV = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": GIT_SAFE_DIR}  # repos may be owned by another uid

DEFAULT_WORKSPACE = "/workspace"  # the container mount of the project workspace: the one reference value for tools that get no --dir

QUALITY_TOOLS = {".rs": ("clippy",), **dict.fromkeys((".js", ".mjs"), ("eslint", "knip", "jscpd", "madge"))}  # default extension -> tools of the quality run
