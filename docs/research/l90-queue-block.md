# L90: who blocked all open queue entries

Question: which writer blocked every open entry of the backlog notes file with `driver exit 0 without a landing step` during batch `backlog-auto-20261225-194653`.

Result: **not recoverable** for the 25-entry set. The code path that writes this reason into the queue is found and proven (see "Writers"). The evidence for the 25-entry scope is missing: the batch history records one id, and the backlog notes file is git-ignored, so it has no history.

## Inspected

- Batch folder `.work/backlog-auto-20261225-194653` (main checkout work folder): `loop.log`, `orch.jsonl`, `reports/`, `leads/`, `index.log`, and the files `.work/backlog-auto-20261225-194653/chain.md`, `.work/backlog-auto-20261225-194653/done-state.json`, `.work/backlog-auto-20261225-194653/tasks-batch.json`.
  - `loop.log` shows five driver launches and the end line `all 16 task(s) reviewed PASS`, with the retro digest.
  - No line in `loop.log`, `orch.jsonl`, `.work/backlog-auto-20261225-194653/chain.md` or `reports/` carries the phrase `without a landing`.
  - No `cs-backlog` call appears in those logs, so no agent ran the block command in this batch.
  - `orch.jsonl` has no event whose name matches `land` or `driver`.
- Loop history file `.work/backlog-loop-state/history.jsonl`: the row for this batch is `result: synced`, `ids: ["L81"]`. No row has the phrase or a note.
- Git history of the backlog notes file `.notes/backlog.md` (resolved by `BACKLOG_NOTES_PATH`): none. The `.notes/` folder is git-ignored (`.gitignore`), so the file has no commits.
- The notes file has one entry about this event, L90. It states 25 open entries were blocked, but names none of their ids. Its state lines for those entries were not searched further: unknown.
- Code paths that call `BacklogStore.block`, found by `lp nav refs`:
  - `backlog_finish.finish_given_up`: blocks each id of `batch.ids` that the store still holds, with `batch.note` as reason.
  - `backlog_wake._start_queued`: blocks the one head feature whose brief is missing, with the brief error.
  - `backlog.py` `_block` (the `cs-backlog block` command): blocks the given id with a given reason.
  - Tests only: `test_backlog_file`, `test_backlog_queue_wake`, `test_backlog_run`, `test_fixer_report`.
- Code paths that write the phrase: `backlog_drive._driver` sets the reason `BACKLOG_REASON_NO_LANDING` when the driver exits 0 and the landing check fails; `_block` then saves the batch as `giving_up` with that note once no retry session is left.

## Writers

Only one code path writes this exact reason into the queue:

1. `backlog_drive._driver`: exit 0 and `backlog_landed.landed` false, so the reason is `BACKLOG_REASON_NO_LANDING`.
2. `backlog_drive._block`: with no retry left, the batch phase becomes `giving_up`, note = the reason.
3. `backlog_wake._advance` then `backlog_wake._finish` call `backlog_finish.finish_given_up`.
4. `finish_given_up` calls `store.block(entry_id, reason)` for each id of `batch.ids` that the store holds.

So the phrase reaches the queue only on the ids of one batch. A block of 25 entries needs a batch whose `ids` holds 25 ids. Batch `backlog-auto-20261225-194653` has `ids: ["L81"]` in the loop history, so it cannot produce a 25-entry block. The 25 entries are not explained by this batch.

## Answers

Each question below asks whether the writer above explains the 25-entry block.

- **A test**: ruled out as the writer in the real notes file, but only in part. Unit test `test_backlog_drive` asserts that a fake driver run with exit 0 and no landing yields `BACKLOG_REASON_NO_LANDING` as note. That test uses a fake, so it reaches the reason but not the queue. Whether a test wrote to the real `.notes/backlog.md` was not checked: unknown.
- **An agent run**: ruled out for this batch. No `cs-backlog` call appears in the batch logs. Unknown for other runs: the batch logs were the only ones inspected.
- **A second wake**: proven possible for one batch, not for 25 entries. `finish_given_up` runs again on a resumed `giving_up` batch and blocks the same `batch.ids` again, with no change in the set. It cannot widen the set. Whether the wake that ran on this batch saw more ids: unknown, because the batch ids record one id.

## Not recoverable

- The 25-entry scope: the batch history lists one id (`L81`), and the L90 entry says 25. Nothing else found names the 25 ids.
- The state of the 25 entries: no git history exists for the notes file, so its earlier content cannot be read back.
- The next step, if the cause is needed: add an audit log line to the `finish_given_up` path that records each id it blocks and the batch id set it used. That needs a new change, not this research.
