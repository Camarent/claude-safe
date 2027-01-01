# Feature prompt: how to write `.work/<feature>/prompt.md`

Read before you write a prompt for `cs-plan run`. The planner, every developer, the reviewers and the auditors see only this text and the code: what you leave open, one of them decides alone. Reasons marked "seen" come from 19 real features (December 2026).

## Before you write
1. Read the code the feature changes (`lp nav`, `lp find`, or the scout agent) and note the file and symbol where each item starts. Seen: prompts that named the exact fault, file or symbol had 21 % failed reviews and 1 stop per 10 tasks; prompts that pointed at a list in another document had 34 to 39 % and 2.3. They were smaller jobs too, so part of this is size.
2. When the source is an older review or plan, check each finding against the code of today. Write down the open ones only. Seen: "check what is already fixed" was left to the planner, and in one feature 1 of its findings was already fixed and 3 more partly.
3. Ask the owner each open question about behaviour, rules or data now, one decision per question, with a recommendation. Write the answers under "Decisions". Seen: one planner settled 19 points alone, from the size of a limit to what the user is asked; planners also chose which tab opens first and which finding to leave out.

## Checklist
Each line must be true before you run `cs-plan run`.

- **Goal:** says what a user or caller can do afterwards, not which code changes.
- **Behaviour:** each item has its trigger, its result and its exact words, names, limits and formats. Seen: "up to a small limit, then ask" came back as two open points: which limit, and what the question looks like.
- **Trigger words are defined.** Say which cases count and which do not. Seen: "a failed answer" was not defined; the code then treated a right answer as a failed one, and the audit sent it back.
- **States it meets:** list the modes and states that exist today and cross this feature, and the result in each: signed out, offline, a failed read, empty, a restricted mode, merged or renamed records, a restart. Seen in 3 of 4 big design features: the prompt did not name the state that failed, each task passed, and the final audit found the fault (an open quiz stayed usable in a restricted mode; writes ignored merged records; data stayed after sign-out). Each cost a fix round.
- **Old data:** say kept, converted or dropped, and how a converted record looks to its reader. Seen: "nothing is dropped" was met, but the carried history used values no screen could show.
- **Renames:** say what changes: the label only, or also ids, file names, docs and tests. Seen: labels changed and ids did not; a developer reported a finished task as missing, and 4 later tasks only corrected names in docs and comments.
- **Out of scope:** each part of a cited source that this feature leaves out is named. Seen: 2 findings were in the cited list and in no goal line; the planner left them out on its own decision.
- **Done when:** one check per behaviour item, as something a person or a test can observe: input, action, result. "Each item has a test" is not a check. Seen: that sentence was in almost every large prompt, and a claim without a working test was still the top reason for failed reviews (15 of 37 findings in two features).
- **No goal that only a later measurement can judge.** Measure first and put the result in the prompt, or make the measurement a lead step and the goal the change itself. Seen: "improve the wording, measured after the merge" made the result worse in one respect and needed a second feature; that one named the exact new sentence, and its one task passed at the first review.
- **Sources:** every cited file exists, with the section or ids that count. The prompt repeats the decisions; it does not only link them.

## Never in a prompt
- How to split the work: tasks, phases, order, number of tasks. The planner decides that. State an order only when the product needs it ("A must not ship without B").
- A model, a turn limit, or a switch of the pipeline.
- Rules about the form of plan files or Test lines. The plan check owns them. Seen: such a rule was in the prompt and a task broke it all the same.
- Rules that hold for every feature (test policy, privacy, forbidden commands). They belong in the project's `CLAUDE.md` or notes; repeated in each prompt they hide the lines that are new.
- A question. An open question goes to the owner before the run.

Work that no developer session can do (a paid call, a login, a manual look) goes under "Lead steps".

## Template
Keep every section. When one is empty, write "none" and the reason.

```
# Feature <name>: <one line>

## Goal
<who can do what afterwards, and why>

## Behaviour
1. <trigger> -> <result>; exact names, texts, limits, formats
2. ...

## States it meets
- <existing mode or state>: <result>

## Decisions
- <decision> (owner, <date>) | planner decides: <point that may go either way>

## Where it lives
- <item>: <file> <symbol>; same pattern already in <file> <symbol>

## Out of scope
- <thing a reader could expect>: <why, or where it goes>

## Done when
- <item 1>: <input, action, observable result>

## Lead steps
- <step, and whether it comes before or after the run>
```

## Example
```
# Feature order-export: export the filtered order list as CSV

## Goal
A shop manager saves the orders on screen as a file for the accountant.

## Behaviour
1. "Export CSV" in the order list saves `orders-YYYY-MM-DD.csv` with the rows of the current filter, in the order shown.
2. Columns: id, created_at (UTC, ISO 8601), customer, total_cents, status. UTF-8, comma, quotes as in RFC 4180.
3. More than 10,000 rows: no file; the text "Narrow the filter: at most 10,000 orders".

## States it meets
- Empty list: the button is disabled. Signed out: the server answers 401 and the sign-in page opens.
- Deleted customer: the cell holds "deleted", never the old name.
- Read-only role: may export (it may see the same rows).

## Decisions
- No background job; the 10,000 limit keeps it in one request (owner, 2026-03-02).
- Planner decides: streamed or built in memory.

## Where it lives
- Filter and sort: `<order query file>` `list_orders`. Button: `<order list file>` `Toolbar`. Same pattern: `<invoice file>` `download_invoices`. (In a real prompt: the full paths.)

## Out of scope
- Excel files and scheduled exports: nobody asked. Old data is not touched.

## Done when
- 1: with a status filter on, the file holds the same ids in the same order as the list.
- 2: a customer named `A "B", C` reads back unchanged with a CSV reader.
- 3: 10,000 rows give a file; 10,001 give the text and no file.
- States: one check per line above, the deleted customer included.

## Lead steps
- After the merge: open one export in the accountant's program.
```
