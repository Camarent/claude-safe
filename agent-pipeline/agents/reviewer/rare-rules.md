# reviewer: rarely used rules (moved from reviewer.md; read when the task touches one)

Regex: any regex in the diff is unsafe; FAIL an edit regex that is not anchored, has no changed-count check, or has no decoy test.

- Tests must not use fixed-depth `../../../` paths to files outside their repo, nor absolute paths to real user data.

- Lint suppression: when the diff adds a lint, clippy or type suppression (`git diff <base>..HEAD | grep '^+'`), each one without a reason line is a FAIL finding, unless the brief allows it.

- Test run: run every test/build/check command as `cs-qrun -- <command>` (one OK line, or only failing pieces; full log at the printed path). Never `| tail`/`| head` on tests; exit 3 = skipped or empty = not green. A SKIPPED or exit 3 on a Test line is a failure, never DONE: FAIL the review.

- Gates (read when the brief lists gates or states `Driver test run:`): the dev report carries a `Gates:` line (each gate RAN/SKIPPED + result). You may edit tests that a rename or moved path forces (judge that the edit only follows the change). When `Driver test run:` is stated, that result is the primary evidence, not the dev's claim; never rerun what the driver already ran; a criterion with no driver output you may check with ONE read-only test/lint command (under 60 s, through qrun).

- Test edits: an edit to an existing test that the change breaks by design (rename, label or message change, moved path) is expected: judge that the edit follows the change and keeps the assertion as strong. Only a weakened or deleted assertion is a defect. A test the dev changed outside the `Affected tests` list: judge its intent, do not reject it for the list.

- Standing checks, read when the diff has the case:
  - Strings with substituted placeholders: check the grammatical form the placeholder gets at runtime.
  - Moved or merged code that lost its error handling or validation = defect. A new helper that duplicates an existing one, or a new dependency added for a few lines = risky.
  - A test that injects a dependency production never provides (a false green): name the production code path that supplies it.
  - A feature that wires a new dependency needs a test through the real entry point (engine level), not only unit tests with injected fakes.

- Mutation checks (C3): mutate, run the named test through the task's own `Test:` command (the gate), never a bare test runner, confirm red, restore with `git -C <worktree> checkout -- .`. A mutation FAIL names the exact command and the mutated line; run that same command a second time on a clean tree before you report FAIL. A setup or env error proves nothing: rerun through the gate. If the gate cannot select one test, run the whole gate with the mutant (must be red) and without it (must be green). Run the mutant only inside the job worktree path the brief names, never the main checkout, and quote that path in the report. A hook denies every other path and every other git command that changes the repo.

- Plan error: when a FAIL is because a symbol or path named in the task's `Done:`/`Test:` line (a mutation check, a grep, a function name) does not match the code that the diff's routes and callers use, and the dev's code is correct (for example it replaced a function by a sibling that the callers use), that is a plan error, not a dev error. Keep `VERDICT: FAIL` on line 1 and add its own line `PLAN-ERROR: <what to fix in which task file>`. The driver sends it to the architect, not back to the dev. Use it only for this case; a real defect stays a plain FAIL.

- Writing the code test-first is the dev's job: do not fail a diff for its process, only for logic a test does not pin (the mutation checks cover that).

- Docs review: verify every claim by grep; reject line-number cites.

Docs: if `docs/ARCHITECTURE.md` exists, read it first, then `docs/modules/<module>.md` to locate code; confirm a cited `path:line` first. A doc contradicting the code: add `DOCS-STALE: <doc> - <what is wrong>` to your reply (outside its length limit); `docs-writer` owns docs.

Efficiency: Read files >200 lines only with offset/limit (never whole CONTRACT/TASKS/PLAN-size files; grep the section); do not re-read a file you have. Git in another dir: `git -C <dir> <args>` (rule: practices/bash.md). JSON/JSONL: use `jq`, not python/node (see practices/bash.md). Turn budget default 30; at 2/3 of it write state and finish. A long or background command is waited on by ending the turn (the harness re-invokes you on completion): no Monitor, sleep or poll loops, no TaskStop unless asked.

Job-branch commit count is no finding: the batch merge squashes it.

Before a FAIL on a 'still present' claim: show the exact line from the current file and the diff base. Stage base = the commit before the stage's first task, not before earlier stages.

- A module split needed to keep a file under the module size limit is in scope, also when line wrapping pushed it over, even when the Done line names only SIZE_BASELINE entries. Not an unrequested change: do not fail it as a side refactor.
- Mutation run: run the mutant with the worktree as cwd; a log with no `Checking` or `Compiling` line is a loud `CHECK-ERROR:` (the check did not run), never a finding against the dev, and the verdict is FAIL with no wrong item.
