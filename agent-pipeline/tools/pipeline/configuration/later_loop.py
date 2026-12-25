"""Named settings of the unattended later.md loop (tools/later_loop.py): the state folder and its files, batch phases, the systemd timer, the Telegram sender and the loop's project setting."""

from .layout import BLOCKED_FILE, GAPS_FILE

LATER_LOOP_BLOCK_FILES = (BLOCKED_FILE, GAPS_FILE)  # the block files of a batch folder, in the order a retry prompt names them, when present
LATER_LOOP_STATE_DIR = "later-loop-state"  # the state folder under the work dir that holds the loop's files
LATER_LOOP_BATCH_FILE = "batch.json"  # the open batch: its id, its phase and its tasks
LATER_LOOP_PAUSE_FILE = "paused"  # the pause flag: while it exists the loop starts no batch
LATER_LOOP_LOCK_FILE = "loop.lock"  # the lock that keeps two loop runs from working on one batch
LATER_LOOP_HISTORY_FILE = "history.jsonl"  # one line per finished batch: its id, its phase and its counts
LATER_LOOP_LAST_SKIP_FILE = "last-skip.json"  # the reason the last wake skipped its run
LATER_LOOP_OUTBOX_FILE = "outbox.jsonl"  # notifications not yet sent; a failed send stays here for the next wake
LATER_LOOP_STATE_VERSION = 1  # the version written into each single-object loop state file; another value is refused
LATER_PHASE_PREPARED = "prepared"  # the batch folder holds its feedback and prompt; no plan yet
LATER_PHASE_PLANNED = "planned"  # the batch has a plan and its tasks run
LATER_PHASE_LANDED = "landed"  # every batch task landed on the batch branch
LATER_PHASE_SYNCED = "synced"  # the batch is merged and the entries it closed are cleared
LATER_PHASE_GIVING_UP = "giving_up"  # the loop stopped on this batch and parked it for a human
LATER_BATCH_PREFIX = "later-auto"  # the name prefix of a batch that the loop opens
LATER_UNIT_SERVICE = "cs-later-loop.service"  # the systemd user unit that runs one loop wake
LATER_UNIT_TIMER = "cs-later-loop.timer"  # the systemd user timer that starts the service
LATER_TIMER_CALENDAR = "hourly"  # the systemd OnCalendar value of the timer
LATER_SECRETS_PATH = ".config/secrets.env"  # the file, below $HOME, that holds the Telegram secrets (mode 600)
LATER_SECRET_TOKEN_KEY = "TELEGRAM_BOT_TOKEN"  # noqa: S105  # a key name in the secrets file, not a credential  # nosec B105  # a key name in the secrets file, not a credential
LATER_SECRET_CHAT_KEY = "TELEGRAM_CHAT_ID"  # noqa: S105  # a key name in the secrets file, not a credential  # nosec B105  # a key name in the secrets file, not a credential
LATER_SENDER_TELEGRAM = "telegram"  # the sender value that sends notifications through the Telegram bot
LATER_SENDER_NONE = "none"  # the sender value that only logs notifications and sends nothing
LATER_TELEGRAM_API = "https://api.telegram.org"  # the Telegram Bot API base URL
LATER_TELEGRAM_TIMEOUT_S = 10.0  # seconds one Telegram request may take
LATER_TELEGRAM_MAX_CHARS = 4096  # most characters Telegram accepts in one message
LATER_TELEGRAM_METHOD = "sendMessage"  # the only Bot API method the sender calls; incoming bot messages are never read
LATER_TELEGRAM_OK_STATUS = 200  # the HTTP status of an accepted Telegram request
LATER_WIP_SUBJECT = "wip(later-loop): save the batch before the loop stops"  # the commit subject of work the loop saves before it stops
LATER_RETRY_PROMPT = (  # the prompt of a retry session: one fixer session on the red gate of the open batch
    "The later-loop batch is red. Read the gate output below, change only what it names, and stop. Do not start a new task."
)
LATER_RETRO_DIR = "retro"  # the folder under a batch folder that holds the retro files
LATER_RETRO_NUMBERS_FILE = "retro-numbers.md"  # the numbers file the retro script writes (one per stage or phase)
LATER_RETRO_NUMBERS_LOG = "retro-numbers.log"  # the output log of the retro numbers command, under the retro folder
LATER_RETRO_CAUSES_FILE = "causes.md"  # the causes file a retro session writes; its presence means the retro ran
LATER_RETRO_SIGNAL_RE = r"^RETRO ([\w-]+):\s*(.*)$"  # one tripped signal line of a numbers file, as retro_numbers renders it
LATER_RETRO_PROMPT = (  # the prompt of a retro session: names the numbers files and the causes file, asks for lessons through cs-later add
    "The later-loop retro found a tripped signal. Read the numbers files: {numbers}. "
    "Write one line per tripped signal with its cause to {causes}. "
    "Add each lesson with cs-later add. Change no code and stop."
)
LATER_SYNC_CMD = "scripts/sync-claude-config.sh --apply"  # the command that syncs ~/.claude from the repo
LATER_LIST_STALE_CMD = "scripts/sync-claude-config.sh --list-stale"  # the command that prints the ~/.claude files a sync would replace
LATER_LIST_STALE_EXIT = 10  # the exit code of LATER_LIST_STALE_CMD when stale files exist; a failure, not a reason to stop
LATER_SYNC_LOG_FILE = "sync.log"  # the state-folder file that keeps the output of LATER_SYNC_CMD
LATER_LIST_STALE_LOG_FILE = "list-stale.log"  # the state-folder file that keeps the output of LATER_LIST_STALE_CMD: one stale file per line
LATER_LOOP_KEY = "later_loop"  # the PROJECT_DEFAULTS key of the loop's settings
LATER_LOOP_SENDER_KEY = "sender"  # the setting that names the notification sender
LATER_LOOP_REPLANS_KEY = "replans"  # the setting of the most re-plans one batch may get
LATER_LOOP_RETRY_KEY = "retry_sessions"  # the setting of the most retry sessions one batch may get
LATER_LOOP_RESUME_KEY = "resume_max"  # the setting of the most resumes of one paused batch
LATER_LOOP_DEFAULT = {  # the later_loop setting when pipeline.json does not set it; a project value replaces the whole object
    LATER_LOOP_SENDER_KEY: LATER_SENDER_TELEGRAM,
    LATER_LOOP_REPLANS_KEY: 1,
    LATER_LOOP_RETRY_KEY: 2,
    LATER_LOOP_RESUME_KEY: 3,
}
LATER_BATCH_TIME_FORMAT = "%Y%m%d-%H%M%S"  # the strftime format of the time part of a batch folder name, after LATER_BATCH_PREFIX
LATER_BATCH_FEEDBACK_DIR = "feedback"  # the folder under a batch folder that holds the open entries file
LATER_BATCH_ENTRIES_FILE = "entries.md"  # the open later entries of a batch, one line each, unchanged from the later file
LATER_BATCH_PROMPT_FILE = "prompt.md"  # the prompt the planner reads for a batch
LATER_BATCH_GAPS_HEADING = "## Gaps from the plan run"  # the heading that holds the gaps of a plan run in the batch prompt
LATER_BATCH_PROMPT = (  # the batch prompt: names the entries file and the rules for planning its entries
    "Plan the later-loop batch of this folder. The open entries are in {entries}. "
    "Read each src file that an entry names. "
    "Plan every entry, and use its done sentence as the proof that it is finished. "
    "Put the id of each entry in the title of each task that closes it, as in '- task-1 <title with the id> - review: ...'. "
    "File each follow-up with cs-later add. Do not start work outside the entries."
)
LATER_PLAN_CMD_NAME = "cs-plan"  # the plan command the loop runs for a batch
LATER_PLAN_RUN_ARG = "run"  # the cs-plan subcommand word of a plan run
LATER_PROMPT_OPT = "--prompt-file"  # the cs-plan run option that names the prompt file of the batch
LATER_LOOP_LOG_FILE = "loop.log"  # the batch folder file that holds the output of the commands the loop runs for the batch
LATER_RETRY_BRIEF = (  # the prompt of a retry session of a batch: names the batch, its block files and the sessions so far
    "The later-loop batch {batch} is blocked. Block files: {blocks}. Retry sessions so far: {attempts}. "
    "Find another approach to the block, change only what it needs, and stop. Do not start a new task."
)
LATER_NO_BLOCKS = "none"  # the block file text of a retry prompt when the batch names no block file
LATER_USAGE_COST_KEY = "cost_usd"  # the session usage key that holds the cost in dollars
LATER_REASON_PLAN_EXIT = "plan run exit {code}"  # the block reason of a plan run that failed; {code} its exit code
LATER_REASON_DRIVER_EXIT = "driver exit {code}"  # the block reason of a driver run that failed; {code} its exit code
LATER_REASON_NO_LANDING = "driver exit 0 without a landing step"  # the block reason of a driver run that exited 0 but landed nothing
LATER_REASON_RESUME_LIMIT = "resume limit {resume_max} passed before the batch landed"  # the note of a batch given up because its wakes went past resume_max; {resume_max} is the setting
LATER_RETRO_NUMBERS_SCRIPT = (
    "retro/retro_numbers.py"  # the shared tool, under the tools folder, that writes the retro numbers of a batch when its numbers file is missing
)
LATER_LOOP_AGENT = "fixer"  # the agent type of the loop's own headless sessions (the retro and the retry); the composition root passes it to claude_args
LATER_REASON_NO_GAPS = "re-plan has no gaps: {error}"  # the block reason of a re-plan whose gaps file is missing; {error} the error text
LATER_PROJECT_OPT = "--project"  # the cs-later-loop option that names one project checkout; repeat it for each project
LATER_LOOP_RUN_CMD = "run"  # the cs-later-loop subcommand that runs one wake per project
LATER_UNITS_DIR = ".config/systemd/user"  # the folder, below $HOME, that holds the systemd user units
LATER_SYSTEMCTL = "systemctl"  # the systemd control command; the timer commands run it with --user
LATER_SYSTEMCTL_USER = "--user"  # the systemctl option that targets the user manager
LATER_SYSTEMCTL_RELOAD = "daemon-reload"  # the systemctl verb that rereads the unit files
LATER_SYSTEMCTL_ENABLE = "enable"  # the systemctl verb that starts a unit at boot and on the timer
LATER_SYSTEMCTL_DISABLE = "disable"  # the systemctl verb that stops a unit from starting
LATER_SYSTEMCTL_NOW = "--now"  # the systemctl option that also starts or stops the unit at once
LATER_PYTHON = "python3"  # the interpreter the service runs the loop tool with
LATER_PYTHON_ISOLATED = "-I"  # the interpreter flag that runs the loop tool with no user site or environment import path
LATER_SERVICE_TYPE = "oneshot"  # the systemd service type: one wake, then the unit is done
LATER_TIMER_PERSISTENT = "true"  # the systemd Persistent value: a missed wake runs at the next start
LATER_TIMER_TARGET = "timers.target"  # the systemd target that the timer is wanted by
LATER_CHECKOUT_MARK = ".git"  # the entry that marks a project folder as a git checkout
LATER_PATH_VAR = "PATH"  # the environment variable the service copies from the caller
