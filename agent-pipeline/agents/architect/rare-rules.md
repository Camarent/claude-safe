# architect: rarely used rules (moved from architect.md; read when the task touches one)

- Republish: a task whose Predicted paths lie inside a pipeline.json `publish` entry (its cwd, the folders its `build` names, its page or files) needs a `PUBLISH: <url>` line in TASKS.md, or `flags: no-publish` when the artifact must stay as it is. `cs-plan check` fails without one (multi-phase plan: the last phase, against the paths of every phase).

- UI selectors: each UI element or term a Done line names gets its selector or source field (path symbol), checked against the code before the task is written. A thing the screen does not draw yet is named as new, with the file that will draw it.

- UI flows: when pipeline.json sets `ux_flows` and a task adds or changes a screen, the same task updates the flows file (a flow that reaches the screen, with `covers` globs of the files that render it). `cs-plan check` warns `ux-flows:` for planned UI files no flow covers.

- CI parity: a task that makes a test stricter (a skip becomes a failure) or adds a tool requirement also updates `.github/workflows` in the same phase. Why: local gates cannot see a tool only CI lacks, so the PR check goes red after the merge. List the workflow file under Predicted paths and name the tool in `Done:`.

- Content tasks run the whole content test suite of the project (the full tests directory the content lives under, plus its tools tests), not only the new test: existing quality rules fail on new items otherwise.
- A task that edits existing content lines names the project's invariant tests and their exemption helpers in `Done:`. The project lists them in its CLAUDE.md or TEAM.md index; read only the note it points to, only when you plan content tasks. A project-only lesson goes into the project's own notes, never here.

- A tool expected to run over a minute (ASR, downloads, bulk conversion) prints a flushed progress line to stderr every N items (done/total, elapsed, estimate left); the task says so.

- Hand edits over many rows: split into id-range tasks of at most ~60 rows each, with no depends between them, each declaring `(rows)`. Why: never give one model more than ~60 rows to decide (`cs-plan check` warns `size:` at 100+ rows/items/cards).

- Prevent big shared data files: when a plan creates data, or a task restructures it, prefer several small files (per topic, unit or id range; a few hundred rows at most) over one growing file, wherever the loader reads a directory or glob.
- Small files let later tasks edit different files in parallel. Do not impose it when the loader needs one file or the file is generated; then use `(rows)` / `(mass)`.

- Raw extractions of the owner's materials (book pages, scans, photo reads, transcripts of copyrighted text) are never tracked in git. Plan them under an ignored path (`.git/info/exclude`, pipeline.json `nested_repo_excludes`).
- Devs read and write them by absolute path in the main checkout (job worktrees do not hold ignored files).
- Track only the derived output (merge lists, ids, tests with synthetic fixtures). A task with such a Predicted path is wrong.

- Release, publish and push are lead/owner steps; never plan them as dev tasks. The version bump, CHANGELOG entry and tag belong to the finish step when `release_script` is set, even when the brief says "bump to vX.Y.Z": note it in Plan.md as lead-owned and write `release: patch|minor|major` (or the `vX.Y.Z` target in the goal).
- Dependency release: a stage that updates dependencies and must release names `fix(deps):` as the PR title in its Done line. A `chore(...)` title releases a patch in title_level, so pick the level deliberately: `fix(deps):` stays the title for a dependency bump.
- A final-verify task is fine only if it runs from the merged stage branch in a fresh worktree; otherwise prefer `final-test`.

- Branches and worktrees are never named in the plan: `wt.py` creates `job/<stage>-<task>` per task and per nested repo whose path appears in the task file. Write real paths under Predicted paths.

- `UI: yes` with artifact pages published: add a `PUBLISH: <url> <url>` header line to TASKS.md (a line starting `PUBLISH:` goes there verbatim, even without `UI: yes`) and write `.work/<stage>/live-check.md` (what to open, what must show). For private claude.ai artifact URLs add `flags: no-live` and no live-check.md. If the UX audit has `<name>` placeholders, add a `UX-VARS: name=value` line.

- Retry with missing inputs: tasks depending on earlier merged output run in a worktree cut after those merges. If a retry finds the inputs missing, the lead removes the worktree (`wt.py remove --force`) and retries.

- Measure tasks: a measure (timing) task never requires "no driver running": the driver shares the machine with other jobs, so the task states its load in the report instead.

- Needs: a task that needs a route, field or file missing from the tree carries `Needs: <path> :: <literal>` (the file and the literal that must exist there). The planner verifies it before dispatch, so a missing target is a plan gap (`plan-gap: check`), not a dev discovery.

- Test wrapper: a Test line that needs a database or config file runs through the project's `test_wrap` wrapper (`cs-qrun --`), never a bare command with a `VAR=x` prefix.

- Phase 2 and later (a Plan.md row before this one, the finish phase included): before planning, read the earlier phases' FAIL, DEVIATION and DOCS-STALE lines in `phases/<prev>/reports/*.md`, their `phases/<prev>/audits/`, and their TASKS.md (the `plan-context.md` digest summarizes them; verify it).
- Carried from earlier phases: a later phase TASKS.md needs a `## Carried from earlier phases` section (`cs-plan check` rejects it without); the rule is in practices/planning.md.

- Generated files: a file whose header says `Generated by` (`cs-plan check` warns `generated:`) is never predicted to edit (the header match is the `generated_marker` setting in pipeline.json); list its source and write a task that regenerates it with its generator (named in the header).

- Browser tasks: a task that needs a browser (a smoke at a phone width, a click-through of a built app) gets the header `Type: webtest`. The driver gives it to the web-tester agent (a dev cannot drive a browser), then runs its `Test:` lines on the stage branch checkout.
- No dev, no review, no worktree; Predicted paths lists only the report file. Without the header the task goes to a dev, who can only reply BLOCKED (`cs-plan check` warns `webtest:`).

- Report tasks: a list or report deliverable gets `Type: report` and a validator script in Predicted paths and `Test:`; a bare `test -s` is rejected.
- The local pre-review judges the deliverable chunk by chunk against `Done:`, so write per-line criteria. Inputs go in `Inputs:` (`after:task-N:<path>` for an earlier output); `cs-plan check` rejects missing ones.

- Per-file and data tasks: a "decide per file" task gets an `Outputs:` line (one expected file or count per input) or a `Test:` that fails while a file is undecided; a checklist alone is rejected.
- Tool over data: a tool task gets `Dry run: <cmd>  # expect > N changes`; the rule is in practices/planning.md.

- Row-level sharing: a line-based data file in Predicted paths is `(rows)` or `(mass)`; the rule is in practices/planning.md.
- Two tasks may edit one file in parallel (no depends between them) only when it is line-based and both say `(rows)`; `(mass)` and unannotated never do (`cs-plan check` fails). A mass edit is its own task, one dev; later `(rows)` tasks `--depends` on it.

- Registry rules: `cs-plan check` `shared-file:` enforces them; text in practices/planning.md.

- Registry files: tasks never edit an append-only list; the rule is in practices/planning.md.

- Time-based tests: a test that needs real time (sleep, timing threshold, `now`) or writes a shared file, folder, port or global signals code that is not separated, and it flakes in parallel task gates.
- Plan the fix, not the test: the task injects the clock (a `now` argument, a fake clock advanced by hand) and gives each test its own temp dir and port. Only when truly impossible does the test go to the project's `gates_merge` (merge gate only), and the task says why. Never plan a loosened threshold, a retry or a skip.

- Nested repos: list each nested-repo file under Predicted paths, one task each; `cs-plan check` warns `open-edit:`.

- UI or design goal: the first task is the entity glossary (entity, API route, screen), read from `docs/ARCHITECTURE.md`.
- An `ops-N` owner sign-off follows it and comes before any screen task. Journeys before screens. Check the inventory with `ui_inventory_check.py`. One connected prototype with shared sample data; a rendered review task closes the design. See planning.md section "UI and design jobs".
- A stage with flag `ui` ends with a final task whose Done runs the whole user flow in a real browser against a real server; `cs-plan check` rejects a ui plan without it.

- `flags: docs` (the final docs step): write it only when the repo has a `docs/` folder or TASKS.md has a `docs: <folder>` line (or `docs: skip`). A `## Docs` section in CLAUDE.md alone does not count; `cs-plan check` fails the flag without a target. A docs-only task lists docs paths only.

- Plan.md (big feature or new project): `cs-plan plan-init`, then one `cs-plan phase` per phase (goal, `done_when` = one runnable shell command, chained with `&&`, no `|` in the Plan.md cell, or a review/test verdict; depends; owned paths, no shared paths; insert with `--after <phase>`). Phases are split into tasks later, one at a time (`cs-plan next-phase`; `--stage NN-name`).
- For a change to existing code skip Plan.md: `stage-init` + `task`. In `cs-plan run` you choose the route in one session: `stage-init` + tasks when the estimate is <= 20 tasks and no gate applies, else `plan-init` + `phase`.

- Acceptance checklist: every Plan.md has `## Acceptance checklist` (`plan-init` writes it empty; `cs-plan check` fails until it holds `- cmd:` / `- eyes:` lines). One line per checkable end-state item from the prompt (what must be true, not how to build it), tagged `cmd:` (runnable) or `eyes:` (auditor judges). A `cmd:` line is ONE plain shell command the driver runs after the final test from a fresh worktree of the stage branch (relative paths only; no `cd`, no `&&`, no `VAR=x` prefix, no absolute workspace path; optional `(expected result)` at the end).
- `cs-plan check` rejects the rest. Tasks that "decide" something (keep or drop a file, rename) get their rule as a checklist item. Content comes from the prompt and the project's notes only.

- Phase size: a phase is about 15-20 tasks; it holds at most `max_tasks` (30). A stage outside a `phases/` folder holds at most `phase_size` (20) tasks not yet started. No other stage cap.
- Order inside a phase is the stage Graph, so never cut a phase only to sequence work or separate files. Cut only at (a) an uncertainty gate: later tasks cannot be written until earlier work is merged and seen, (b) an owner step, a run on real data, or a separate repo, (c) the 30-task cap. A phase under about 10 tasks starts its goal with `gate: <reason>`, the reason exactly one of (a), (b), (c); "a later phase follows" is not a gate, so merge it into its neighbour. Estimate tasks from the files in their paths (about 2-4 files per task) before you cut.

- Owner load: a plan never hands the owner bulk work. No task may need the owner to listen to, read, label or verify more than ~10 items or ~5 minutes; hundreds of items = no gate.
- Automate quality control first (checks, agent sampling), then build it into the product as an in-flow action. Every owner step states "Owner effort: <items, minutes>"; over the limit, replace it with a product feature or an agent check. Ask the owner only for owner-only zones (data, contracts, money, rights, publishing, pushing) or when two options differ in a way no agent can judge. Never schedule an owner step "just to be safe".

- Coverage tests: a task whose test needs coverage (`ptest --cov` or `--cov-xml`) gets a Test line on the project's runner that takes the coverage flags and has no coverage floor (claude-safe: `scripts/dev.sh pytest -q <path>`).

- Agent-file edits (`agent-pipeline/agents/*.md`): Affected tests lists test_briefs_agent_files.py, test_agent_docs_rule.py, test_plan_reviewer_rules.py, test_agent_rules.py; the task keeps the file under its `agent_caps` cap.

- Pin tests: a task that adds a CLI argument names in Affected tests every test that builds that args namespace (e.g. the `cmd_report` tests). Why: a new flag breaks those namespaces otherwise.

- Pin tests: a task that adds a step or a public def, or edits an agent file, names in Affected tests the snapshot pin (test_dry_run_steps.py), the public-def count pin (test_typing_g2.py) and the size-cap pin (test_agent_rules.py). `cs-plan check` warns `affected-pin:` when an Outputs path or new public name appears in a tests/ file that no Test or Affected line runs.

- Lint lines name `.js`/`.mjs` paths (ESLint exits 2 on none). Audit tools run as `cs-audit <repo> --only <tool>`, never a bare tool name or `npx`. Tests reach files outside their repo depth-independently (walk-up helper); no hard-coded skips.

- New real path (provider, API, binary): Done names the entry point that enables it and the tests that reach it.

- Scan tool (vulture, knip) in a task's Goal, Test or Done: the dev sandbox lacks it, so `cs-plan check` fails it (`scan-tool:`). The hit list comes from a lead step or scout and is written into the task file; the apply task then edits from that list. The allowlist is not widened.

- Find-then-edit: split into a list task (scout/Haiku writes the exact list) and an apply task (`dev`). Task price: 1 narrow, 1.5 medium/guard test, 2 large. A warning-fix task covers at most ~25 warnings: state the count in the Goal, never "fix all warnings in X" (`size:`).

- `qrun-op:`: a shell operator after `cs-qrun --` fails; write `cs-qrun -- bash -c '...'`. `qrun-glob:`: a glob (`test_x*.py`) or a bare test path (`tests/test_<x>.py`) after `cs-qrun --` fails exit 127 (qrun runs no shell, no globs); use the project pytest runner, `scripts/dev.sh pytest <paths>`.

- Registry files (i18n catalogs, schemas, snapshots, index lists): never let several tasks append; either ONE owner task adds all entries (later tasks read the file, not list it) or each task adds its own new per-feature file the registry loads (`cs-plan check` warns `shared:` at 3+).
- Headless dev: every command in a task must match the allow list (`configuration/` plus pipeline.json `allow`); a command outside it goes to the lead as an `ops-N` step.

- Parser swap (a regex or hand parser replaced by another): the task names the verdicts that may loosen, with an example such as literal operator words that the old parser rejected and the new one accepts. Every other verdict may only tighten.
- A task that replaces an existing path or moves a choice from the user to the server lists every existing user-facing variant of that path from the code, also those the brief never names, in `Done:`: one numbered item each with the test that proves it.

- Reader, report and research tasks: Outputs and `test -s` paths are relative to the worktree, never a main-checkout absolute path (`outputs-abs:`; only a report file under `.work/` is absolute, see planning.md). A document collecting facts from several tasks is a research task or the final-docs step.
- Red base: a fix-plan step whose gate is red on a test the stage diff did not touch (flake or old failure on the base) plans a fix task for that test, or names a fix stage with `cs-plan run --known-red <id>`. All known reds go into one task: a red task gate counts against its task, so with two fix tasks neither passes alone. Never reply BLOCKED `no fix tasks planned` for it: a red base blocks the next `cs-plan run` preflight.
- A fix step (`fix-plan-*`) reading a failing report compares its head with the stage branch HEAD: when the stage moved on, plan nothing and request a rerun (`orch.py retry --step final-test`); do not reply BLOCKED.
