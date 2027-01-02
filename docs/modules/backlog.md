---
paths: [agent-pipeline/tools/cs_backlog.py, agent-pipeline/tools/cs_backlog_loop.py, agent-pipeline/tools/pipeline/backlog_*.py, agent-pipeline/tools/pipeline/configuration/backlog*.py]
summary: the backlog file (.notes/backlog.md), its entry format and cs-backlog tool (add, list, seen, close, block, run ID..., queue-feature), the agent permissions on it, the unattended backlog.md loop with its state and lock, the driver refusal while a batch holds the loop lock, wake order, giving up, notification, timer, the queue of features with its batch cap and held features, and how-to
---
# backlog

## Purpose
The backlog file holds the work that waits for a later batch: one line per item. The `cs-backlog` tool adds, lists, closes and blocks its entries, and runs chosen entries as one batch. An unattended loop takes the open entries, runs a batch of them through the planner and the driver, and reports the result through Telegram.

## C1 File format and commands
- An entry is `- L42 2026-12-25 [kind] problem | done: check | src: path | from: project`, with an optional `detail: text` before `from`, then an optional `cost: 1.50 USD, 20 min` and an optional `blocked: reason` field.
- `kind` is one of `bug`, `change`, `lesson`, `nit`, `docs`. `problem` is one sentence and has a length limit. `done` is one checkable sentence, written by the session that files the entry, never by the owner.
- `src` is left out when empty. Several reports join with a comma.
- `detail` is the evidence in words (at most `BACKLOG_DETAIL_MAX` characters) of an entry filed with `--pipeline`, which has no `src`.
- `from` is added by the tool: the checkout folder name, or `name@batch` when `CS_BACKLOG_BATCH` is set.
- No value holds the separator or a line break.
- A comment line `next-id: L43` sits at the top. It is written in the same atomic replace as the entries.
- With a missing or doubled mark, the next id is the highest of all marks and of every entry id, plus one.
- Any other line is unparsed. It is kept byte for byte, listed and reported, and never batched.
- Commands of `cs-backlog`:
  - `add --kind K --problem TEXT --done TEXT [--src S ...]` prints the new entry line; with `--pipeline`, `--detail TEXT` takes the place of `--src`. A duplicate or an entry that reports finished work is refused. How to write an entry the loop can run with no person: `agent-pipeline/practices/backlog-entry.md` (`BACKLOG_ENTRY_GUIDE`), which its `--help` names.
  - `seen ID [--cost USD] [--minutes M] [--src S ...]` adds what the problem cost this time to the entry, in place of a second entry, and prints the line. The caller decides which entry it is: the wording of two reports always differs. One call adds at most `BACKLOG_SEEN_MAX_USD` and `BACKLOG_SEEN_MAX_MIN`.
  - `list` prints the open entries, the blocked ones with their reason, and the unparsed lines.
  - `close ID` removes the entry.
  - `block ID --why TEXT` holds the entry back from a batch; `block ID --clear` releases it.
  - `pause` and `resume` set and clear the loop's pause flag.
  - `run ID...` runs the chosen entries as one batch through the loop, under the loop lock (see C12).
- Only `backlog_file.py` opens the queue file; every other module goes through `backlog_store` and its entries, so the storage can change in one place. The command guard refuses a shell write to it (`cmd_guard_queue.py`: a redirect, an in-place edit, `tee`, `cp` onto it, `git checkout` or `restore` of it, a removal or move of its folder, a python, node, perl or ruby text that writes it, a script the same command writes and runs). A read passes, also in a python text that writes another file. The guard does not see a script file that an earlier call wrote, and a test process that writes it gets a `PermissionError` (see [tests.md](tests.md)).
- A project folder that is not the root of its own git checkout is refused, so a wake on a plain folder inside another checkout never reaches the outer queue.
- `--pipeline`, in place of `--repo`, names the project the pipeline is built in: a fault of the pipeline goes there from any project, and `from` says only `another-project`, or `another-project@loop` when a loop session filed it (`pipeline_store`). That backlog may be public: `--src` is refused, and so is a text (`--detail` too) that names the filing project or the home folder. The path comes from `CS_PIPELINE_PROJECT`, else from the file the config sync leaves in the Claude home (`pipeline_project`); without one the command refuses.
- `--repo` defaults to the main checkout of the current directory. A worktree writes to the main checkout's file.
- Writes hold an exclusive flock on the open notes folder, with a wait limit. A reader never sees a half-written file.
- A hand-written line that does not parse is reported by `list`, never dropped.

## C3 Agents and permissions
- A caller with an agent type may run `add`, `list` and `seen` only. It never runs `close`, `block`, `pause`, `resume`, `run`, `queue-feature` or the loop tool.
- The lead may run all subcommands.
- The loop calls the library directly. It uses the launcher setting of the project and adds no permission flag.
- The guard that enforces this reads the command text, including command substitution and backtick forms.

## C4 Loop settings
- The settings sit under the `backlog_loop` key of `PROJECT_DEFAULTS`. `pipeline.json` cannot change them; one PC can, in `pipeline.local.json`, where a value replaces the whole object.
- Keys and defaults:
  - `sender`: `telegram` sends through the bot; `none` only logs the notification.
  - `replans`: re-plans of one batch after plan-review gaps (default 1).
  - `retry_sessions`: retry sessions of one batch before the failed step runs again (default 2).
  - `resume_max`: resumes of one unfinished batch before it is given up (default 3).
  - `batch_cap`: most small queue entries in one batch (default 30); at least 1.
  - `self_filed_limit`: the self-fed count at which only entries from a person start a batch (default 2); see C18.
  - `folder_days`: days a batch folder under `WORK_DIR` may stay untouched before the prune deletes it (default 30); 0 switches the prune off; see C19.
- `watch` (the project folders the stuck reminder reads) and `stuck_hours` (the hours before it sends) are settings too: see C17.

## C5 Loop state
- The state folder `backlog-loop-state` sits in the work folder. It holds:
  - the open batch (`batch.json`): version 1, batch, ids, origins, titles, phase, replans, retries, resumes, started, note;
  - the paused flag (`paused`);
  - the loop lock (`loop.lock`);
  - the history (`history.jsonl`): batch, result, ids, self_fed, cost, chain_cost;
  - the last skip reason (`last-skip.json`);
  - the outbox (`outbox.jsonl`): texts not yet sent; a failed send stays here for the next wake.
- Phases:

| Phase | Action |
|---|---|
| prepared | run cs-plan; pass `--reuse` when a re-plan ran or the batch folder holds `Plan.md` |
| planned | run the driver, which continues from its log |
| landed | sync, then list stale files |
| synced | close the ids, retro, message, history, drop the state |
| giving_up | block the ids, park the branch, retro, message, history, drop the state |

- The phase and each counter are saved before the action. Every action is safe to repeat.
- `resumes` counts the wakes that found an open batch. Above `resume_max`, a batch before `landed` goes to `giving_up`. A `landed` batch closes its ids and reports the failed sync.
- After a batch that gave up, no new batch starts while its work branch holds work the release branch never held (`has_unmerged`, `backlog_git.py`; a later change of the same file does not count): a batch cut from the release branch would conflict with it. One message names the batch and the branch. Merge the branch or delete it, and the next wake starts a batch.
- Success is exit 0 plus a landing step.
- Exit `EXIT_LIMIT` of the plan gives one re-plan with the gaps. Every other failure starts a retry session. When the driver stopped on open asks (`EXIT_BLOCKED`), it runs again only if that session changed the block (`fixer_hook.block_state`): another block text, a retry or skip event, a new `DONE` or `PASS` report in the stage log (`orch.py retry --verify` writes one), a changed `TASKS.md` or task file, or a fix report with the status `fixed`. Otherwise the batch gives up at once. An open ask no fixer session may take starts no retry session ([fixer](fixer.md), Who handles a block). One that needs the lead (a decision, a `Test:` line no dev can help, or the fixer's last try used) ends the batch at once with the line for the lead. Where only a rung is missing, the driver runs again, as it sends that rung itself: this counts as a retry, and the same block after it ends the batch. When the only ask is the size of the plan (more than `max_tasks` plus its margin), the loop sends one message with the count and runs the driver again, which then runs the whole plan: no session, no retry counted. The branch is kept. A retry session writes a fix report with a cause in every case, also when the driver named no ask.
- A landed entry its examiner found not met is not closed: it stays open, a note with the finding behind its own detail, and is blocked when a second batch leaves it so ([examiner](examiner.md)).
- A batch takes its entries into `.work/<batch>/` as `feedback/entries.md` and `prompt.md`.

- The retro of a batch files tasks and fixes nothing (`backlog_retro.py`): one session takes the three costliest signals and files one task for each root cause, and each line of the causes file ends with `task <id> in the project`, `task <id> in the pipeline project` or `no task: <reason>`. A missing file or answer is logged; it never stops the batch.

## C6 Wake order
1. Take the loop lock, or exit.
2. Paused: exit.
3. Send a waiting outbox text.
4. A plan run lock or a driver lock is held: exit.
5. A batch is open: resume it.
6. No open entry: exit.
7. Dirty checkout, or not on the release branch: skip, and notify once per reason.
8. GitHub origin and gh not logged in: skip, and notify once per reason. No batch starts or resumes.
9. Else start a batch.

No step before the resume or the start call runs a model. Entries added during a batch wait for the next wake.

## C18 Chain of batches
- The chain is the run of wakes of one project in `cs-backlog-loop run` (`cs_backlog_loop.main`), a loop and not a recursion. Each wake takes and gives back the loop lock. The next wake starts at once while the last one ended a batch synced with no failure reason and entries stay open.
- The chain stops on a pause, a gave-up batch, a landed batch left open, a synced batch with a sync failure reason, any skip, or an exception. The next project then starts.
- When the tools fingerprint differs after a wake, no further batch runs in that process: the process re-execs `run` with the current and the remaining projects. When that wake did not sync, the chain of the current project has stopped: only the remaining projects are passed. Without a re-exec the chain of that project stops.
- `self_filed_limit` (default 2): when the last history row was self-fed at or above it, a batch of only self-filed entries (filed by a batch of this project, or by the loop of another project) does not start, by chain or timer. The skip is sent once. At the limit, a batch of the entries a person filed starts, and self-fed resets. `run_chosen` is not limited.

## C7 Giving up
- Leftover changes are committed on the batch branch as a `wip(backlog-loop)` commit. Then the checkout goes to the release branch.
- Nothing is stashed, reset or deleted.
- On failure the checkout stays where it is, and the message says so.

## C8 Notification
- The message carries counts, ids, short titles, the entries closed, the entries added by the run's audits and reviews, a plain-language summary of each closed entry, and how to pause.
- The loop sends one start message when a batch opens (`batch_start_message`) and one end message when it ends. The driver sends no start or end inside a batch. The tail-command line is sent as a Telegram `pre` entity over that line (UTF-16 units, no `parse_mode`), so it renders monospace.
- `self_fed` is the previous value plus one when every origin is this project at an earlier batch, or `another-project@loop`. Otherwise it is 0.
- `chain_cost` sums that chain.
- `cost` is a list-price estimate: it sums `session_totals` and `read_runs` over all metrics files of the batch. The loop records its own sessions with `record_run`.
- An error shows its class and HTTP status. It never shows the URL, the token or the chat id.
- Telegram accepts a bounded message size. A longer text goes out as numbered parts (`split_message` in `message_split.py`): nothing is dropped. A part ends at a blank line, else at a line end, else at a sentence end. The outbox keeps only the parts that were not sent.
- The bot is send-only. The loop never reads or acts on incoming messages.

## C16 Message layout and state marks
- Every loop message starts with a title line built by `header`: the state mark, the project, the name, a colon and the result.
- The state marks, one per state, only on the title of a message or of a group of entries:
  - 🟡 started: a run or batch that is under way (result `started`);
  - 🏁 finished: a result in the done set (`done`, `synced`, `planned`);
  - ⛔ blocked: any other result, a failure or a skip; also the title of the blocked entries;
  - ✅ closed, ⏳ left open and 🆕 filed by the batch: the titles of these groups of entries.
- The body is short blocks with a blank line between them (`message`). An end message groups the entries by state. The block of a closed entry is its id and title, then one line per landed task; the block of any other entry is its id and title, then `Why:`.
- A title, a reason and a failure are whole sentences. A first sentence over the character limit of its line is a log line, not a sentence: `see the batch log.` stands there.
- Secrets and URLs never reach a message (see the secret patterns of `backlog_message.py`).

## C17 Silent blocks and the stuck reminder
- A blocked driver run sends no end message when it stops. Only a run that exits done sends its end message (`run_end_message`); a blocked exit, an exception or another exit code sends nothing. The start message is unchanged.
- The stuck reminder (`stuck_reminder.py`, called from each loop wake) sends one message for a stop that stayed blocked at one point for `stuck_hours`. Its title carries the blocked mark (C16).
- A stop is a stage with a `BLOCKED.md` file, or the open batch of the loop, with no live driver.
- A batch whose branch or pull request is merged gets no reminder, also when a block file is left over (`backlog_merged.py`).
- The clock of a stop restarts when its step moves or its stage log grows (progress), or when `BLOCKED.md` is written again (another block). A live driver holds the clock still.
- Each stop sends at most one reminder until it moves or progresses again. The sent flag and the clock live in the loop's state file `stuck-reminder.json`.
- Settings under the `backlog_loop` key:
  - `watch`: the project folders the reminder reads. Absent, it reads the loop's own project.
  - `stuck_hours`: the hours a stop may stay blocked before the reminder sends (default 2). The timer wakes hourly and the clock starts at the first wake that sees the stop, so the message can come up to two hours after the limit.
- The reminder is a second call: a run the owner started has told its block already ([fixer](fixer.md), Who hears of a block). A block whose question the owner got needs no reminder. While the loop works a batch, no wake runs and the reminder comes later.
- The reminder message names the reason (`stuck <hours> h at <where>: no progress and no live driver`), the stage, and the open question for the owner or that no decision is needed yet. A folder that raises is logged, and the other folders still run.

## C9 Timer
- A oneshot service `cs-backlog-loop.service` and an hourly persistent timer `cs-backlog-loop.timer` live in the systemd user units folder.
- The unit holds the caller's `PATH`, the watched projects, no token, no chat id and no permission flag.
- Only `install` writes the units and enables the timer. `uninstall` disables it and removes the units.
- No other script installs or starts the timer: `run.sh`, the Dockerfile, the entrypoint and the config sync never do.
- Install needs `systemctl` on `PATH`. A project that is not a git checkout is refused before any file is written.
- The queue rules (C14, C15) must be in place before the timer is installed: a timer that runs an older loop starts batches the queue rules would hold back.

## C10 Line cites
- This contract names symbols only. It has no line cites.

## C12 Run of chosen entries
- `cs-backlog run ID...` runs the named open entries as one batch, now, under the loop lock that a wake takes. The pause flag does not stop it.
- It refuses before any batch starts, and the message names the cause:
  - the loop lock is held by another batch;
  - an open batch exists: the next loop wake resumes it;
  - a `cs-plan` run holds the plan run lock, or a stage driver runs in this checkout;
  - the checkout is dirty, or not on the release branch;
  - a GitHub origin with gh not logged in;
  - an id is unknown, blocked, or given twice.
- A run without ports refuses too: nothing runs.

## C13 Driver refusal while a batch holds the lock
- While the loop lock is held and the open batch is not the batch the driver runs for (`CS_BACKLOG_BATCH`), a hand-started driver is refused: its message says the backlog loop holds the lock and only the batch's own driver may run.
- The check runs before the driver starts any step. A free lock, or the batch's own name, lets the run go on.
- An unreadable batch state refuses the run; it names no batch.

## C14 Queue of a project and features
- The queue of a project is one queue of small entries and features, read in queue order (`queue_order`). Small entries that cost `BACKLOG_COST_MIN_USD` or more come first, costliest first (`cost_weight`: USD plus the minutes at `COST_HOUR_USD` an hour); the rest, and all features among themselves, stay oldest first. A project has one roadmap: the queue is that roadmap, and no second queue runs beside it.
- `batch_cap` (the `backlog_loop` setting, default 30, see the C4 keys) is the most small entries one batch takes.
- `next_batch` picks the next batch: a ready feature alone, or up to `batch_cap` small entries, in queue order. The next ready feature stops the pick, so a feature never shares a batch with other entries.
- A feature is held when a blocked feature comes before it in queue order (`held_features`). A held feature waits until the blocked feature before it is released.
- Blocked entries are skipped, never picked.
- `cs-backlog queue-feature --problem TEXT --done TEXT --prompt-file PATH` files a feature with its own brief. The brief is relative to the repo, or absolute inside it. The lead only runs it. A loop session never runs it: it is refused when `CS_BACKLOG_BATCH` is set, and nothing is written.
- A feature has the kind `feature`, which is not one of the small kinds of C1.
- A feature batch writes its brief as the batch prompt (`write_feature_batch`). A feature whose brief cannot be read is blocked with its reason. The loop sends one message that names it, and no batch folder or state is written.
- A feature phase that waits for a person writes the block text `manual check for the lead`. The batch then gives up with the reason `a person must check: <check>` and its ids are blocked. The lead does the check, then releases the entry with `cs-backlog block ID --clear`.
- `cs-backlog run ID` runs one feature as its own batch under the loop lock (see C12). Given with other ids, a feature refuses the run before any folder is written.
- The wake, the give-up and the skip texts, and the run notices of docs/modules/scripts.md, share one message format: the message builders of backlog_message.py (`skip_message`, `end_message`) and the run notices (`run_end_message`, `start_message`), each with counts, ids, short titles and the reason, so one reader can follow every message.

## C15 Released features and batch rules
- A released feature starts a new batch. Its old work stays on the parked branch of the giving-up step (C7); the new batch never reuses that branch.
- The queue rules of C14 must be in place before the timer is installed (see C9).

## C19 Batch folder prune
- Each wake of a project that is not paused deletes the old batch folders under `WORK_DIR` before a batch starts, holding the loop lock. `cs-backlog-loop prune --project PATH` lists what would go and deletes nothing. The prune covers every watched project folder (`watch`), not only the woken one.
- A folder is deleted only when its whole name is the batch prefix and a time stamp, it is a real directory, every entry in it is older than `folder_days`, no run holds its feature lock, and no registered worktree lies in it.
- Kept, whole project: the loop lock is held by another run, a stage driver is live, a plan run holds its lock, a batch is open, or the batch state or the worktree list cannot be read. Kept, one folder: a newer entry inside it, an unreadable entry, a symlink in place of the folder. A symlink inside a deleted folder is removed as a link; its target is never touched.

## Invariants and gotchas
- A batch never starts on a dirty checkout or off the release branch.
- Writes to the backlog file are serialised by the flock. The pause and the lock affect only the loop, never the agents' `add`, `list` and `seen`.
- One loop run holds the loop lock from start to end, for a wake and for a `run` alike.

## Why
- One line per item keeps the file greppable and mergeable. The unparsed-line rule keeps a hand-written line intact.
- Every loop action repeats safely, so a session cut by time resumes from the saved phase.
- A hand-started driver must not change a checkout a batch is using.

## How to set up and run the loop
1. Sync the Claude home: `scripts/sync-claude-config.sh --apply` from master.
2. Set up the Telegram bot. Create the untracked secrets file `~/.config/secrets.env` and put the two Telegram keys in it: `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Run `chmod 600` on it. Neither key goes into the repo, a log or a command line. The same file also holds `GH_TOKEN`: the token the batch uses for gh (push and pull requests on the project repo). It stays out of the repo, the log and the command line too. Check it with the live test and the journal in steps 5 and 6.
3. Install the timer for the project: `python3 -I agent-pipeline/tools/cs_backlog_loop.py install --project PATH`. It writes the units and enables the timer.
4. Let the user services run after logout: `loginctl enable-linger $USER`.
5. Run a live test from the timer itself: `systemctl --user start cs-backlog-loop.service`.
6. Read the log: `journalctl --user -u cs-backlog-loop.service`.
7. Pause the loop: `cs-backlog pause`. A running batch finishes; no new batch starts. Resume with `cs-backlog resume`.
8. Run chosen entries now: `cs-backlog run ID...`. It refuses while the loop holds its lock.
10. Uninstall: `python3 -I agent-pipeline/tools/cs_backlog_loop.py uninstall`.

## Depends on / used by
- Depends on: the planner and the driver of the pipeline (`cs-plan`, the stage driver), `record_run` for the session metrics, the Telegram sender, systemd user units.
- Used by: the review path (it files its lines through the store), and the agents, the fixer included, which may run `add`, `list` and `seen`.
