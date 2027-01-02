"""Named settings of the unattended backlog.md loop (tools/cs_backlog_loop.py): the state folder and its files, batch phases, the systemd timer, the Telegram sender and the loop's project setting."""

from .backlog import BACKLOG_ENTRY_GUIDE
from .layout import BLOCKED_FILE, GAPS_FILE

BACKLOG_LOOP_BLOCK_FILES = (BLOCKED_FILE, GAPS_FILE)  # the block files of a batch folder, in the order a retry prompt names them, when present
BACKLOG_LOOP_STATE_DIR = "backlog-loop-state"  # the state folder under the work dir that holds the loop's files
BACKLOG_LOOP_BATCH_FILE = "batch.json"  # the open batch: its id, its phase and its tasks
BACKLOG_LOOP_PAUSE_FILE = "paused"  # the pause flag: while it exists the loop starts no batch
BACKLOG_LOOP_LOCK_FILE = "loop.lock"  # the lock that keeps two loop runs from working on one batch
BACKLOG_LOOP_HISTORY_FILE = "history.jsonl"  # one line per finished batch: its id, its phase and its counts
BACKLOG_LOOP_LAST_SKIP_FILE = "last-skip.json"  # the reason the last wake skipped its run
BACKLOG_LOOP_OUTBOX_FILE = "outbox.jsonl"  # notifications not yet sent; a failed send stays here for the next wake
BACKLOG_LOOP_STATE_VERSION = 1  # the version written into each single-object loop state file; another value is refused
BACKLOG_PHASE_PREPARED = "prepared"  # the batch folder holds its feedback and prompt; no plan yet
BACKLOG_PHASE_PLANNED = "planned"  # the batch has a plan and its tasks run
BACKLOG_PHASE_LANDED = "landed"  # every batch task landed on the batch branch
BACKLOG_PHASE_SYNCED = "synced"  # the batch is merged and the entries it closed are cleared
BACKLOG_PHASE_GIVING_UP = "giving_up"  # the loop stopped on this batch and parked it for a human
BACKLOG_BATCH_PREFIX = "backlog-auto"  # the name prefix of a batch that the loop opens
BACKLOG_UNIT_SERVICE = "cs-backlog-loop.service"  # the systemd user unit that runs one loop wake
BACKLOG_UNIT_TIMER = "cs-backlog-loop.timer"  # the systemd user timer that starts the service
BACKLOG_TIMER_CALENDAR = "hourly"  # the systemd OnCalendar value of the timer
BACKLOG_SECRETS_PATH = ".config/secrets.env"  # the file, below $HOME, that holds the Telegram secrets and GH_TOKEN (mode 600)
BACKLOG_SECRET_TOKEN_KEY = "TELEGRAM_BOT_TOKEN"  # noqa: S105  # nosec B105  # KEEP: a key name in the secrets file, not a credential
BACKLOG_SECRET_CHAT_KEY = "TELEGRAM_CHAT_ID"  # noqa: S105  # nosec B105  # KEEP: a key name in the secrets file, not a credential
BACKLOG_GH_TOKEN_KEY = "GH_TOKEN"  # noqa: S105  # nosec B105  # KEEP: a key name in the secrets file, not a credential
BACKLOG_SENDER_TELEGRAM = "telegram"  # the sender value that sends notifications through the Telegram bot
BACKLOG_SENDER_NONE = "none"  # the sender value that only logs notifications and sends nothing
BACKLOG_TELEGRAM_API = "https://api.telegram.org"  # the Telegram Bot API base URL
BACKLOG_TELEGRAM_TIMEOUT_S = 10.0  # seconds one Telegram request may take
BACKLOG_TELEGRAM_MAX_CHARS = 4096  # most characters Telegram accepts in one message
BACKLOG_TELEGRAM_METHOD = "sendMessage"  # the only Bot API method the sender calls; incoming bot messages are never read
BACKLOG_TELEGRAM_OK_STATUS = 200  # the HTTP status of an accepted Telegram request
BACKLOG_TAIL_COMMAND = "tail -f"  # the command a start message gives to follow the live log of a run; the sender marks its line monospace
LIVE_LOG_FILE = "driver.log"  # the live log file of a run, in the run's work folder; it grows while the run works
LIVE_LOG_TEE = ("tee", "-i", "-a")  # the tee command and options that copy a run's output into LIVE_LOG_FILE, interrupts ignored, appended
LIVE_LOG_TEE_WAIT_S = (
    5.0  # seconds a run waits for its tee to end after the output is restored; a longer wait is killed, so a grandchild holding the pipe never hangs the run
)
RUN_NOTICE_FILE = (
    "run-notice.json"  # the state file of a run's start notice, in the run's work folder; it exists while the run has sent its start and has not exited 0
)
BACKLOG_WIP_SUBJECT = "wip(backlog-loop): save the batch before the loop stops"  # the commit subject of work the loop saves before it stops
BACKLOG_RETRY_PROMPT = (  # the prompt of a retry session: one fixer session on the red gate of the open batch
    "The backlog-loop batch is red. Read the gate output below, change only what it names, and stop. Do not start a new task."
)
BACKLOG_RETRO_DIR = "retro"  # the folder under a batch folder that holds the retro files
BACKLOG_RETRO_NUMBERS_FILE = "retro-numbers.md"  # the numbers file the retro script writes (one per stage or phase)
BACKLOG_RETRO_NUMBERS_LOG = "retro-numbers.log"  # the output log of the retro numbers command, under the retro folder
BACKLOG_RETRO_CAUSES_FILE = "causes.md"  # the causes file a retro session writes; its presence means the retro ran
BACKLOG_RETRO_SIGNAL_RE = r"^RETRO ([\w-]+):\s*(.*)$"  # one tripped signal line of a numbers file, as retro_numbers renders it
BACKLOG_RETRO_PROMPT = (  # the prompt of a retro session: it files tasks and never fixes; {numbers} the numbers files, {causes} the file it writes
    "The backlog-loop retro found tripped signals. Read the numbers files: {numbers}. "
    "Take the three costliest `top-cost` signals over all files; when there are fewer, fill up with other signals. "
    "Find the root cause of each in the logs and fix reports of the batch. Fix nothing and change no code: file a task. "
    "One root cause is one task, also when several signals show it: a task that a fix report names for it is its task. "
    "Else look for it in `cs-backlog list` and in `cs-backlog list --pipeline`, and only when neither has it, run `cs-backlog add` "
    f"by the rules of {BACKLOG_ENTRY_GUIDE}. "
    "Then run `cs-backlog seen ID --cost USD --minutes M` once for the task, with the numbers of its signals. "
    "A fault of the pipeline (its agents, tools or rules) goes to the pipeline project: use `--pipeline` on each of these commands. "
    "That backlog may be public: write no project name, path or data there, and no `--src`; the evidence goes in `--detail`. "
    "Write one line per root cause to {causes}: its signals, the root cause, and at the end `task <id> in the project`, "
    "`task <id> in the pipeline project` or `no task: <reason>`. Then stop."
)
BACKLOG_SYNC_CMD = "scripts/sync-claude-config.sh --apply"  # the command that syncs ~/.claude from the repo
BACKLOG_LIST_STALE_CMD = "scripts/sync-claude-config.sh --list-stale"  # the command that prints the ~/.claude files a sync would replace
BACKLOG_LIST_STALE_EXIT = 10  # the exit code of BACKLOG_LIST_STALE_CMD when stale files exist; a failure, not a reason to stop
BACKLOG_SYNC_LOG_FILE = "sync.log"  # the state-folder file that keeps the output of BACKLOG_SYNC_CMD
BACKLOG_LIST_STALE_LOG_FILE = "list-stale.log"  # the state-folder file that keeps the output of BACKLOG_LIST_STALE_CMD: one stale file per line
BACKLOG_LOOP_KEY = "backlog_loop"  # the PROJECT_DEFAULTS key of the loop's settings
BACKLOG_LOOP_SENDER_KEY = "sender"  # the setting that names the notification sender
BACKLOG_LOOP_REPLANS_KEY = "replans"  # the setting of the most re-plans one batch may get
BACKLOG_LOOP_RETRY_KEY = "retry_sessions"  # the setting of the most retry sessions one batch may get
BACKLOG_LOOP_RESUME_KEY = "resume_max"  # the setting of the most resumes of one paused batch
BACKLOG_LOOP_CAP_KEY = "batch_cap"  # the setting of the most queue entries one batch may take
BACKLOG_LOOP_WATCH_KEY = "watch"  # the setting of the project folders the stuck reminder reads; absent means the loop's own project
BACKLOG_LOOP_STUCK_HOURS_KEY = "stuck_hours"  # the setting of the hours a run may stay blocked at one point before the reminder sends
BACKLOG_LOOP_STUCK_HOURS = 2  # the stuck_hours value when the backlog_loop setting does not set it
BACKLOG_STUCK_STATE_FILE = "stuck-reminder.json"  # the loop state file that keeps the stuck reminder's clock per watched stage
BACKLOG_STUCK_NAME = "backlog loop"  # the name in the title line of a stuck reminder
BACKLOG_STUCK_REASON = (
    "stuck {hours} h at {where}: no progress and no live driver"  # the reason of a stuck reminder; {hours} the limit, {where} the stage and step
)
BACKLOG_STUCK_REASON_LABEL = "Reason: "  # the label that starts the reason line of a stuck reminder
BACKLOG_STUCK_STAGE_LABEL = "Stage: "  # the label that starts the stage line of a stuck reminder
BACKLOG_STUCK_STEP_KEYS = ("task", "step")  # the keys of a stage log event that name the step it is at, the first one set wins
BACKLOG_STUCK_NO_STEP = ""  # the step text of a stop whose log names no step
BACKLOG_LOOP_CAP = 30  # the batch_cap value when no source sets it
BACKLOG_LOOP_DEFAULT = {  # the backlog_loop setting when no source sets it; a value replaces the whole object
    BACKLOG_LOOP_SENDER_KEY: BACKLOG_SENDER_TELEGRAM,
    BACKLOG_LOOP_REPLANS_KEY: 1,
    BACKLOG_LOOP_RETRY_KEY: 2,
    BACKLOG_LOOP_RESUME_KEY: 3,
    BACKLOG_LOOP_CAP_KEY: BACKLOG_LOOP_CAP,
}
BACKLOG_MANUAL_BLOCK = "manual check for the lead"  # the block file text a feature phase writes when it waits for a person
BACKLOG_REASON_MANUAL = "a person must check: {check}"  # the block reason of a phase that waits for a person; {check} is the check the person makes
BACKLOG_REASON_NEEDS_LEAD = (  # the block reason of a driver block whose open ask the fixer gives back (FIX_LEFT_OPEN)
    "the lead must decide {ask}: its fix report {report} says {status}"  # {ask} is the ask, {report} its fix report, {status} its status word
)
BACKLOG_BATCH_TIME_FORMAT = "%Y%m%d-%H%M%S"  # the strftime format of the time part of a batch folder name, after BACKLOG_BATCH_PREFIX
BACKLOG_BATCH_FEEDBACK_DIR = "feedback"  # the folder under a batch folder that holds the open entries file
BACKLOG_BATCH_ENTRIES_FILE = "entries.md"  # the open backlog entries of a batch, one line each, unchanged from the backlog file
BACKLOG_BATCH_PROMPT_FILE = "prompt.md"  # the prompt the planner reads for a batch
BACKLOG_BATCH_GAPS_HEADING = "## Gaps from the plan run"  # the heading that holds the gaps of a plan run in the batch prompt
BACKLOG_BATCH_PROMPT = (  # the batch prompt: names the entries file and the rules for planning its entries
    "Plan the backlog-loop batch of this folder. The open entries are in {entries}. "
    "Read each src file that an entry names. "
    "Plan every entry, and use its done sentence as the proof that it is finished. "
    "Put the id of each entry in the title of each task that closes it, as in '- task-1 <title with the id> - review: ...'. "
    "File each follow-up with cs-backlog add. Do not start work outside the entries."
)
BACKLOG_PLAN_CMD_NAME = "cs-plan"  # the plan command the loop runs for a batch
BACKLOG_PLAN_RUN_ARG = "run"  # the cs-plan subcommand word of a plan run
BACKLOG_PROMPT_OPT = "--prompt-file"  # the cs-plan run option that names the prompt file of the batch
BACKLOG_LOOP_LOG_FILE = "loop.log"  # the batch folder file that holds the output of the commands the loop runs for the batch
BACKLOG_RETRY_BRIEF = (  # the prompt of a retry session of a batch: names the batch, its block files and the sessions so far
    "The backlog-loop batch {batch} is blocked. Block files: {blocks}. Retry sessions so far: {attempts}. "
    "Find another approach to the block, change only what it needs, and stop. Do not start a new task."
)
BACKLOG_RETRY_REPORT = (  # added to BACKLOG_RETRY_BRIEF when the block names no open ask, as after a failed plan run
    " Then write a fix report: {reports}. It starts with the lines {fields}, with one cause of {causes}, then says what you changed; "
    "write `status: {status}` only when the block is cleared."
)
BACKLOG_RETRY_PROOF = (  # added to BACKLOG_RETRY_BRIEF when the block names open asks; {reports}: the fix report path of each, {fields}: its header lines
    " The driver runs again only when the block changed: you wrote a retry or skip event for an open ask (`orch.py retry` or `skip`), cleared it with "
    "`orch.py retry --verify`, corrected a task file, or wrote its fix report with `status: {status}`: {reports}. "
    "Write that report in every case: it starts with the lines {fields}, with one cause of {causes}, then says what you changed. "
    "When you could not clear the block, its status is `{lead}` and the batch ends here."
)
BACKLOG_NO_BLOCKS = "none"  # the block file text of a retry prompt when the batch names no block file
BACKLOG_USAGE_COST_KEY = "cost_usd"  # the session usage key that holds the cost in dollars
BACKLOG_REASON_PLAN_EXIT = "plan run exit {code}"  # the block reason of a plan run that failed; {code} its exit code
BACKLOG_REASON_DRIVER_EXIT = "driver exit {code}"  # the block reason of a driver run that failed; {code} its exit code
BACKLOG_REASON_SAME_BLOCK = "{reason}; the retry session left the block as it was"  # the note of a batch that gives up after such a session
BACKLOG_REASON_NO_LANDING = "driver exit 0 without a landing step"  # the block reason of a driver run that exited 0 but landed nothing
BACKLOG_REASON_RESUME_LIMIT = "resume limit {resume_max} passed before the batch landed"  # the note of a batch given up because its wakes went past resume_max; {resume_max} is the setting
BACKLOG_RETRO_NUMBERS_SCRIPT = (
    "retro/retro_numbers.py"  # the shared tool, under the tools folder, that writes the retro numbers of a batch when its numbers file is missing
)
BACKLOG_LOOP_AGENT = "fixer"  # the agent type of the loop's own headless sessions (the retro and the retry); the composition root passes it to claude_args
BACKLOG_REASON_NO_GAPS = "re-plan has no gaps: {error}"  # the block reason of a re-plan whose gaps file is missing; {error} the error text
BACKLOG_PROJECT_OPT = "--project"  # the cs-backlog-loop option that names one project checkout; repeat it for each project
BACKLOG_LOOP_RUN_CMD = "run"  # the cs-backlog-loop subcommand that runs one wake per project
BACKLOG_UNITS_DIR = ".config/systemd/user"  # the folder, below $HOME, that holds the systemd user units
BACKLOG_SYSTEMCTL = "systemctl"  # the systemd control command; the timer commands run it with --user
BACKLOG_SYSTEMCTL_USER = "--user"  # the systemctl option that targets the user manager
BACKLOG_SYSTEMCTL_RELOAD = "daemon-reload"  # the systemctl verb that rereads the unit files
BACKLOG_SYSTEMCTL_ENABLE = "enable"  # the systemctl verb that starts a unit at boot and on the timer
BACKLOG_SYSTEMCTL_DISABLE = "disable"  # the systemctl verb that stops a unit from starting
BACKLOG_SYSTEMCTL_NOW = "--now"  # the systemctl option that also starts or stops the unit at once
BACKLOG_PYTHON = "python3"  # the interpreter the service runs the loop tool with
BACKLOG_PYTHON_ISOLATED = "-I"  # the interpreter flag that runs the loop tool with no user site or environment import path
BACKLOG_SERVICE_TYPE = "oneshot"  # the systemd service type: one wake, then the unit is done
BACKLOG_TIMER_PERSISTENT = "true"  # the systemd Persistent value: a missed wake runs at the next start
BACKLOG_TIMER_TARGET = "timers.target"  # the systemd target that the timer is wanted by
BACKLOG_CHECKOUT_MARK = ".git"  # the entry that marks a project folder as a git checkout
BACKLOG_PATH_VAR = "PATH"  # the environment variable the service copies from the caller
BACKLOG_TMPDIR_VAR = "TMPDIR"  # the environment variable of the temporary folder; its folder is one more root a service PATH never names
# the temporary and runtime folders: a service PATH never names them or a folder under them; a match, not a file written here
BACKLOG_TEMP_ROOTS = (
    "/tmp",  # noqa: S108  # nosec B108  # KEEP: a path the PATH filter matches against, never written
    "/var/tmp",  # noqa: S108  # nosec B108  # KEEP: a path the PATH filter matches against, never written
    "/run",
)
BACKLOG_LOGINCTL = "loginctl"  # the login manager command that reports whether linger is on for a user
BACKLOG_LOGINCTL_SHOW = "show-user"  # the loginctl verb that prints the properties of a user
BACKLOG_LINGER_PROPERTY = "Linger"  # the loginctl property that holds whether the user's units run after logout
BACKLOG_LINGER_YES = "yes"  # the Linger value when linger is on
BACKLOG_LINGER_NO = "no"  # the Linger value when linger is off
BACKLOG_LOGINCTL_VALUE = "--value"  # the loginctl option that prints only the property value, without the property name
# the note install prints when linger is off
BACKLOG_LINGER_OFF_NOTICE = "linger is off: the timer runs only while you are logged in. `loginctl enable-linger` makes it run after logout too."
# the note install prints when linger cannot be read
BACKLOG_LINGER_UNKNOWN_NOTICE = "could not check linger (loginctl is missing or failed): the timer runs only while you are logged in unless linger is on."
BACKLOG_GIVE_UP_STEPS = (  # the start of a give-up note and the step it names, in the order they are tried
    ("plan run exit", "plan"),
    ("driver exit", "driver"),
    ("a person must check", "driver"),  # the note of a driver block that waits for a person (BACKLOG_REASON_MANUAL)
    ("the lead must decide", "driver"),  # the note of a driver block whose fixer gives an ask back (BACKLOG_REASON_NEEDS_LEAD)
)
BACKLOG_STEP_UNKNOWN = "unknown"  # the step of a give-up whose note names neither the plan run nor the driver
BACKLOG_ROOT_CAUSE_UNKNOWN = "unknown"  # the root cause of a give-up whose batch folder has no BLOCKED.md text
BACKLOG_PHASE_STATUS_DONE = "done"  # the status a Plan.md phase row holds once the phase is built
BACKLOG_NOTHING_BUILT = "nothing built"  # the built line of a give-up batch with no done phase
BACKLOG_GIVE_UP_DECISION = (  # the decision a give-up message asks the owner for, with the recommendation
    "Decide: retry the batch after the root cause is fixed, or park its entries for a person. Recommended: retry."
)
BACKLOG_GH_REFUSAL = "The backlog loop refused the batch: gh is not logged in. Set GH_TOKEN in ~/.config/secrets.env (mode 600), then the loop plans again."  # the refusal text the loop sends when the gh login probe fails
