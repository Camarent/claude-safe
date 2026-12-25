"""Named settings of the unattended later.md loop (tools/later_loop.py): the state folder and its files, batch phases, the systemd timer, the Telegram sender and the loop's project setting."""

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
LATER_SECRETS_PATH = ".config/claude-safe/later-telegram.env"  # the file, below $HOME, that holds the Telegram secrets (mode 600)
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
LATER_RETRO_CAUSES_FILE = "causes.md"  # the causes file a retro session writes; its presence means the retro ran
LATER_RETRO_SIGNAL_RE = r"^RETRO ([\w-]+):\s*(.*)$"  # one tripped signal line of a numbers file, as retro_numbers renders it
LATER_RETRO_PROMPT = (  # the prompt of a retro session: names the numbers files and the causes file, asks for lessons through cs-later add
    "The later-loop retro found a tripped signal. Read the numbers files: {numbers}. "
    "Write one line per tripped signal with its cause to {causes}. "
    "Add each lesson with cs-later add. Change no code and stop."
)
LATER_SYNC_CMD = "scripts/sync-claude-config.sh --apply"  # the command that syncs ~/.claude from the repo
LATER_LIST_STALE_CMD = "scripts/sync-claude-config.sh --list-stale"  # the command that prints the ~/.claude files a sync would replace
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
    "File each follow-up with cs-later add. Do not start work outside the entries."
)
