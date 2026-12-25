---
paths: [agent-pipeline/tools/later.py, agent-pipeline/tools/later_loop.py, agent-pipeline/tools/pipeline/later_*.py, agent-pipeline/tools/pipeline/configuration/later*.py]
summary: the later file (.notes/later.md), its entry format and cs-later tool, the agent permissions on it, the unattended later.md loop with its state, wake order, giving up, notification, timer and how-to
---
# later

## Purpose
The later file holds the work that waits for a later batch: one line per item. The `cs-later` tool adds, lists, closes and blocks its entries. An unattended loop takes the open entries, runs a batch of them through the planner and the driver, and reports the result through Telegram.

## C1 File format and commands
- An entry is `- L42 2026-12-25 [kind] problem | done: check | src: path | from: project`, then an optional `blocked: reason` field.
- `kind` is one of `bug`, `change`, `lesson`, `nit`, `docs`. `problem` is one sentence and has a length limit. `done` is one checkable sentence, written by the session that files the entry, never by the owner.
- `src` is left out when empty. Several reports join with a comma.
- `from` is added by the tool: the checkout folder name, or `name@batch` when `CS_LATER_BATCH` is set.
- No value holds the separator or a line break.
- A comment line `next-id: L43` sits at the top. It is written in the same atomic replace as the entries.
- With a missing or doubled mark, the next id is the highest of all marks and of every entry id, plus one.
- Any other line is unparsed. It is kept byte for byte, listed and reported, and never batched.
- Commands of `cs-later`:
  - `add --kind K --problem TEXT --done TEXT [--src S ...]` prints the new entry line. A duplicate or an entry that reports finished work is refused.
  - `list` prints the open entries, the blocked ones with their reason, and the unparsed lines.
  - `close ID` removes the entry.
  - `block ID --why TEXT` holds the entry back from a batch; `block ID --clear` releases it.
  - `pause` and `resume` set and clear the loop's pause flag.
  - `convert --map PATH` converts old unparsed lines (see C2).
- `--repo` defaults to the main checkout of the current directory. A worktree writes to the main checkout's file.
- Writes hold an exclusive flock on the open notes folder, with a wait limit. A reader never sees a half-written file.
- A hand-written line that does not parse is reported by `list`, never dropped.

## C2 Conversion of old entries
- A map file is a JSON list of items with `match`, `kind`, `problem` and `done`.
- `match` is the start of exactly one unparsed line. A match on zero or on two lines is an error.
- The full old text goes to a detail file that `src` names.
- Unmapped lines stay as they are.
- A problem that duplicates an open entry is refused, so a second run of the map does not double the entries.

## C3 Agents and permissions
- A caller with an agent type may run `add` and `list` only. It never runs `close`, `block`, `pause`, `resume`, `convert` or the loop tool.
- The lead may run all subcommands.
- The loop calls the library directly. It uses the launcher setting of the project and adds no permission flag.
- The guard that enforces this reads the command text, including command substitution and backtick forms.

## C4 Loop settings
- The settings sit under the `later_loop` key of the project's `PROJECT_DEFAULTS` in `pipeline.json`. A project value replaces the whole object.
- Keys and defaults:
  - `sender`: `telegram` sends through the bot; `none` only logs the notification.
  - `replans`: re-plans of one batch after plan-review gaps (default 1).
  - `retry_sessions`: retry sessions of one batch before the failed step runs again (default 2).
  - `resume_max`: resumes of one unfinished batch before it is given up (default 3).
- The watched projects are the `--project` arguments that install writes, not a setting.

## C5 Loop state
- The state folder `later-loop-state` sits in the work folder. It holds:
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
- Success is exit 0 plus a landing step.
- Exit `EXIT_LIMIT` of the plan gives one re-plan with the gaps. Every other failure starts a retry session.
- A batch takes its entries into `.work/<batch>/` as `feedback/entries.md` and `prompt.md`.

## C6 Wake order
1. Take the loop lock, or exit.
2. Paused: exit.
3. Send a waiting outbox text.
4. A plan run lock or a wave lock is held: exit.
5. A batch is open: resume it.
6. No open entry: exit.
7. Dirty checkout, or not on the release branch: skip, and notify once per reason.
8. Else start a batch.

No step before the resume or the start call runs a model. Entries added during a batch wait for the next wake.

## C7 Giving up
- Leftover changes are committed on the batch branch as a `wip(later-loop)` commit. Then the checkout goes to the release branch.
- Nothing is stashed, reset or deleted.
- On failure the checkout stays where it is, and the message says so.

## C8 Notification
- The message carries counts, ids, short titles, the entries closed, the entries added by the run's audits and reviews, a plain-language summary of each closed entry, and how to pause.
- `self_fed` is the previous value plus one when every origin is this project at an earlier batch. Otherwise it is 0.
- `chain_cost` sums that chain.
- `cost` is a list-price estimate: it sums `session_totals` and `read_runs` over all metrics files of the batch. The loop records its own sessions with `record_run`.
- An error shows its class and HTTP status. It never shows the URL, the token or the chat id.
- Telegram accepts a bounded message size; a longer text is trimmed before it is sent.
- The bot is send-only. The loop never reads or acts on incoming messages.

## C9 Timer
- A oneshot service and an hourly persistent timer live in the systemd user units folder.
- The unit holds the caller's `PATH`, the watched projects, no token, no chat id and no permission flag.
- Only `install` writes the units and enables the timer. `uninstall` disables it and removes the units.
- No other script installs or starts the timer: `run.sh`, the Dockerfile, the entrypoint and the config sync never do.
- Install needs `systemctl` on `PATH`. A project that is not a git checkout is refused before any file is written.

## C10 Line cites
- This contract names symbols only. It has no line cites.

## How to set up and run the loop
1. Sync the Claude home: `scripts/sync-claude-config.sh --apply` from master.
2. Convert the old entries: `cs-later convert --map PATH`. The map file follows C2.
3. Set up the Telegram bot. Create the untracked secrets file `~/.config/secrets.env` and put two keys in it: `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Run `chmod 600` on it. Neither key goes into the repo, a log or a command line.
4. Install the timer for the project: `python3 -I agent-pipeline/tools/later_loop.py install --project PATH`. It writes the units and enables the timer.
5. Let the user services run after logout: `loginctl enable-linger $USER`.
6. Run a live test from the timer itself: `systemctl --user start cs-later-loop.service`.
7. Read the log: `journalctl --user -u cs-later-loop.service`.
8. Pause the loop: `cs-later pause`. A running batch finishes; no new batch starts. Resume with `cs-later resume`.
9. Uninstall: `python3 -I agent-pipeline/tools/later_loop.py uninstall`.

## Invariants and gotchas
- A batch never starts on a dirty checkout or off the release branch.
- Writes to the later file are serialised by the flock. The pause and the lock affect only the loop, never the agents' `add` and `list`.

## Why
- One line per item keeps the file greppable and mergeable. The unparsed-line rule keeps old text intact during conversion.
- Every loop action repeats safely, so a session cut by time resumes from the saved phase.

## Depends on / used by
- Depends on: the planner and the driver of the pipeline (`cs-plan`, the stage driver), `record_run` for the session metrics, the Telegram sender, systemd user units.
- Used by: the fixer and the review path (they file their later lines through the store), and the agents, which may run `add` and `list`.
