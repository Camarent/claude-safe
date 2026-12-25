---
paths: [agent-pipeline/tools/later/, agent-pipeline/tools/pipeline/later_loop.py]
summary: the later file (.notes/later.md), its entry format, the agent permissions on it, the unattended later.md loop with its state, wake order, giving up, notification and timer
---
# later

## Purpose
The later file holds the work that waits for a later batch: one line per item. The `cs-later` tool adds and lists its entries. An unattended loop takes the open entries, runs a batch of them through the planner and the driver, and reports the result through Telegram.

## C1 File format
- An entry is `- L42 2026-12-25 [kind] problem | done: check | src: path | from: project`, then an optional `blocked: reason` field.
- `src` is left out when empty. Several reports join with a comma.
- No value holds the separator or a line break.
- A comment line `next-id: L43` sits at the top. It is written in the same atomic replace as the entries.
- With a missing or doubled mark, the next id is the highest of all marks and of every entry id, plus one.
- Any other line is unparsed. It is kept byte for byte, listed and reported, and never batched.
- Writes hold an exclusive flock on the open notes folder, with a wait limit.
- The file is the one of the main checkout, also when the command runs from a worktree.
- `from` is the checkout folder name, or `name@batch` when the entry point passes a batch.

## C2 Conversion of old entries
- A map file is a JSON list of items with `match`, `kind`, `problem` and `done`.
- `match` is the start of exactly one unparsed line. A match on zero or on two lines is an error.
- The full old text goes to a detail file that `src` names.
- Unmapped lines stay as they are.

## C3 Agents and permissions
- A caller with an agent type may run `add` and `list` only. It never runs the loop tool.
- The lead may run all subcommands.
- The loop calls the library directly. It uses the launcher setting of the project and adds no permission flag.

## C4 Loop state
- The state folder `later-loop-state` sits in the work folder. It holds:
  - the batch state: version 1, batch, ids, origins, titles, phase, replans, retries, resumes, started, note;
  - the paused flag;
  - the loop lock;
  - the history: batch, result, ids, self_fed, cost, chain_cost;
  - the last skip reason;
  - the outbox.
- Phases:

| Phase | Action |
|---|---|
| prepared | run cs-plan; pass `--reuse` when a plan exists |
| planned | run the driver, which continues from its log |
| landed | sync, then list stale files |
| synced | close the ids, retro, message, history, drop the state |
| giving_up | block the ids, park the branch, retro, message, history, drop the state |

- The phase and each counter are saved before the action. Every action is safe to repeat.
- `resumes` counts the wakes that found an open batch. Above `resume_max`, a batch before `landed` goes to `giving_up`. A `landed` batch closes its ids and reports the failed sync.
- Success is exit 0 plus a landing step.
- Exit `EXIT_LIMIT` of the plan gives one re-plan with the gaps. Every other failure starts a retry session. There are at most two retries, then the failed step runs again.

## C5 Wake order
1. Take the loop lock, or exit.
2. Paused: exit.
3. Send a waiting outbox text.
4. A plan run lock or a wave lock is held: exit.
5. A batch is open: resume it.
6. No open entry: exit.
7. Dirty checkout, or not on the release branch: skip, and notify once per reason.
8. Else start a batch.

No step before the resume or the start call runs a model.

## C6 Giving up
- Leftover changes are committed on the stage branch. Then the checkout goes to the release branch.
- Nothing is stashed, reset or deleted.
- On failure the checkout stays where it is, and the message says so.

## C7 Notification
- `self_fed` is the previous value plus one when every origin is this project at an earlier batch. Otherwise it is 0.
- `chain_cost` sums that chain.
- `cost` sums `session_totals` and `read_runs` over all metrics files of the batch. The loop records its own sessions with `record_run`.
- An error shows its class and HTTP status. It never shows the URL.

## C8 Timer
- A oneshot service and an hourly persistent timer live in the user units.
- The watched projects are the `--project` arguments that install writes.
- The unit carries the caller's `PATH`.

## C9 Line cites
- This contract names symbols only. It has no line cites.

## Invariants and gotchas
- A batch never starts on a dirty checkout or off the release branch.
- Writes to the later file are serialised by the flock. A reader never sees a half-written file.

## Why
- One line per item keeps the file greppable and mergeable. The unparsed-line rule keeps old text intact during conversion.
- Every loop action repeats safely, so a session cut by time resumes from the saved phase.

## Depends on / used by
- Depends on: the planner and the driver of the pipeline (`cs-plan`, the stage driver), `record_run` for the session metrics, the Telegram notifier, systemd user units.
- Used by: the fixer and the review path (they file their later lines through the store), and the agents, which may run `add` and `list`.
