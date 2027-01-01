# Backlog entry: how to write one that runs without you

Read before `cs-backlog add`. The unattended loop takes open entries on a timer and gives the planner only the entry line and the files it names in `--src`. No person explains it. The planner uses the `--done` sentence as the proof that the entry is finished. Counts below come from about 480 real entries (December 2026); "landed" is the result of a code review of 162 of them.

## File or not
Run `cs-backlog list` first.

| What you have | Do |
|---|---|
| A fault that happened, with its place | file it |
| A fault an open entry already describes, in other words too | `cs-backlog seen ID`, with `--cost`, `--minutes` and `--src` when you know them. One fault was filed twice from the same report |
| Finished work, a passed check, a praise line | nothing. 15 entries said "C3: DONE"; 9 were closed as junk, 6 went into a batch and cost planning |
| A red test or open finding of a branch that is not merged | fix it in that stage. Once the branch lands, the entry is stale |
| A choice only the owner can make | ask the owner; file the work after the answer |
| A step on a host, an account or another computer (login, system package) | tell the owner. No agent can do it: three such entries stayed open through every batch |
| "Measure", "compare", "try out" with no fault | nothing, or a question to the owner. 1 of 9 landed in full |
| An idea with no failure behind it | nothing. The owner closed 6 such entries with no result |
| A new feature or a redesign | a feature with its own prompt (`feature-prompt.md`); the lead queues it. Faults landed in 67 of 99 cases, `change` entries in 18 of 51 |
| Output of a test or a trial run | nothing. Check that you are in the real project |

## The fields
- `--problem` (at most 200 characters): what happens, in which command, file or symbol, and under which condition. Start with the place. State what you saw, not the fix. Write "suspected" before a cause you did not prove.
- `--done` (at most 200 characters): the command, input or test case, and the result that proves it. It must be false today and make sense without the run you came from. Never "fixed", "the problem in the file is fixed", "fixed by review X": 34 entries had such a text, and it proves nothing.
- `--src`: the file with the evidence, a path that will still exist next week. The planner reads each one.
- `--detail` (at most 1,000 characters, one line, only with `--pipeline`): the evidence in words, in place of `--src`. It stays in the entry line, so the planner reads it.
- `--kind`: `bug` a wrong result; `change` a wanted difference in behaviour; `lesson` a rule an agent or check should follow; `nit` a small flaw with no wrong result; `docs` text only.

One fault per entry. An entry closes only as a whole, so one hard part keeps the finished parts open. Two places of one cause are one entry.

## When 200 characters are not enough
The limit refused about 20 real entries; some shortened texts lost the function names or numbers that led to the fault.
1. Keep the place, the condition and the wrong result. Drop the story, the cause you suspect and the cost.
2. Put the rest (error line, steps to repeat it, other places, numbers) in the report or a notes file, and name it in `--src`.
3. With `--pipeline` there is no `--src`: put the rest in `--detail`. That backlog may be public, so no text may hold a project name, path or data. Write `<project>` or `<file>` in their place, also in a quoted error line; the command refuses only the name of your project and your home folder, the rest is up to you. The function or command name of the pipeline still goes in `--problem`.
4. Still too long: it is two faults, or a feature.

## Examples
| Weak | Good |
|---|---|
| problem: "Import is flaky, not diagnosed"; done: "The import works" | problem: "`import orders` exits 0 and drops the last row when the file has no final newline"; done: "a file of 3 rows without a final newline gives 3 orders; a test covers it" |
| problem: "Review failed twice on task 7"; done: "The review passes" | problem: "The dev brief does not ask for a test of the empty input, so review failed twice on it"; done: "the dev brief text names the empty-input test; a test asserts the line" |
| problem: "Leftovers: retry text, old alias, wrong exit code"; done: "All fixed" | three entries, each with its own command and expected result |
| done: "the owner confirms the default" | ask first, then done: "with no setting, `export` writes UTC times" |

## Before you press enter
1. Could someone who never saw your run find the place from this line and its `--src` or `--detail`?
2. Could a script or a test tell that `--done` is false today and true later?
3. Is it one fault, and is no open entry about it?
