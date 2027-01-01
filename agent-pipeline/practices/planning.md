# Planning: read when ordering a plan

Plan rules the architect acts on live in `agents/architect.md`. Entry route: ORCHESTRATOR.md.

- A change to the pipeline itself is planned and reviewed as project agnostic: no language, layout or toolchain is assumed, commands come from the project's configuration and files, and what cannot be run is reported as not checked (`practices/pipeline-dev.md`, Rules).
- Who plans: a big block of several stages = ONE `architect` call for the whole block (plan + task files). Small stage, bug pack, screenshot fixes = `architect` too. Model ladder and ESCALATE: `practices/orch-pipeline.md`; the lead does not escalate to Opus on its own.
- Planner split: big plans go in 2 passes (outline + TASKS.md graph, then task files), first file by turn 25; check with `retro/agent_cost.py` after the run.
- Release in a brief: name only the level (`release: minor`) or the target `vX.Y.Z` in the goal. Never list "bump version / CHANGELOG / tag" as work: the finish step does it (see "No bump phase").
- Planner brief template (hand briefs): Goal / Decisions already made / Context pack (ctxpack `path:START-END`, plus the warning/count lists when relevant) / Out of scope / Output files / turn cap / "run brieflint on task files". For a replaced path or a user-to-server move, the brief lists every existing user-facing variant of that path (from the code) and requires a test for each. Write it to `.work/<stage>/brief-*.md` with the findings file path and send "reply in 3 lines". Planners always get a pack; prose costs ~50 tool calls.
- Dev and reviewer briefs: "no new lint/clippy allow without a reason line; the reviewer flags it". `audit/audit_run.py <repo> --base <ref>` lists the suppressions added in `<ref>...HEAD` as findings (tool `suppression`).
- Dev brief for new Python files: list the owner's lint rules: E402 (no assignment between `sys.path.insert` and imports: inline the expression), E731 (no lambda assignment), SIM117 (combine nested `with`), PLW1510 (`subprocess.run` needs explicit `check=`), RUF100 (no unused noqa), I001 (import order per the owner's config).
- Group risk review: one call over a set of related tasks, default `architect` on Sonnet (ladder: `practices/orch-pipeline.md`).
- After a lead fix use `skip` or `retry --from review` (Haiku reviewer), never a full dev `retry`. When all work sits in place on `stage/<feature>` (no job branches), `skip` the merger step.
- Task test lists must include tests that assert retired or removed sets: only the merge run catches those. Parallel branches adding JS files can break sibling tests that hard-code script lists: say so in the brief.
- In-place mode: merge agents tick only their own task line in TASKS.md; the merger writes only its report.

## Changing a plan while it runs
Do not widen a task by hand when it needs other work first. Insert a task ahead of it: `cs-plan task --stage S --before N ...` (details in ORCHESTRATOR.md "Graph, not queue"). Done or in-flight tasks keep their ids and `Depends:` lists; the new task gets the next free id and task-N waits for it by a `depends` edge. Keep the new task small: `cs-plan check` runs on the result.

## Plan form: depends graph only
A plan's TASKS.md has the header `Graph: depends`, and each task names its `Depends:` list; no task has a group id. Spaces in a depends list do not matter. A row of the `## Tasks` section that cannot be read fails the plan check and stops the driver; it is never skipped. The driver starts a task once the tasks it depends on are merged. Merge batches are keyed `b<k>` (step `merge-b<k>`). A TASKS.md with tasks and without the header is not run: the driver asks the lead and the plan check reports it. Plan such a stage again. An older driver cannot read a log with `b<k>` ids: run a stage with a driver of the same version or later.

## Risk and audit effort (defines "risky"; read by planners, used by `orch.py` flags)
The planner writes one `flags:` line in TASKS.md (`ui docs no-merge no-test no-audit no-publish audit-low audit-high`) from the whole stage, not per task:
- **High** (`audit-high` + a `high-because: <one line naming the category and the file/format>` line) when the stage touches any of: (1) data that cannot be recovered: migrations, deletes, rewrites of stored or user data, changed data/file formats; (2) a public contract other code or users depend on: API, CLI, schema, wire/file format, ids; (3) auth, secrets, permissions, money, personal data; (4) outward-facing or history-changing steps: publishing, push, history rewrite, deploy config.
- **Low** (`audit-low`) when the whole stage is small (about <= 5 files and <= 150 changed lines) AND touches none of the four categories above: docs, tests-only, copy, layout, mechanical or pattern-copy edits.
- **Medium** (no flag) for everything else, and whenever unsure.
- A request line starting `PUBLISH:` (artifact URLs to republish): copy it verbatim into TASKS.md as a header line and write no other `PUBLISH:` line. The driver's republish step reads only TASKS.md; `cs-plan check` fails when the request has the line and TASKS.md lacks it.
- Exec of a config-supplied path (`subprocess`, shell, spawn): the task file states the trust boundary (who writes the config) and the allowed-path rule (root, no `..`, no symlink escape, no shell string), with a C<n> test for a path outside it.
- Spec vs existing gates: run the full suite and strict validators on the base first, then list the gates and tests the change must touch (insert-only checks, N-only tests, `--strict` modes) with each exception in the task spec.
- A rule that must match existing data ("X only on Y"): before fixing the rule text, count violations against current data (a C<n> in Done with its proving command) and decide the exception-list shape (file, key, owner) in the task.
The lead may override the line before `/run-feature`; `audit-high` without `high-because:` is ignored by `orch.py`.

## Task type, inputs and report tasks (`cs-plan check`)
- Header `Type:` is one of the four types (default `code`; any other value is a plan error):
  - `code`: a repo diff; dev, Test line, reviewer, quality run.
  - `report`: a list/report file, not a repo diff.
  - `research`: one tracked `Outputs:` path, see below.
  - `webtest`: runs a browser flow that already exists and writes only its report.
- A `report` task delivers a list/report file, not a repo diff: the driver runs dev, test run, local pre-review in file mode (over the token budget `PREREVIEW_INPUT_TOKENS` the pre-review is skipped, never chunked), then the reviewer, with no quality run.
- Validator rule: a `report` task whose `Test:` is only an existence check (`test -s`, `test -f`, `[ -s ... ]`, `ls`) fails `cs-plan check`. Write a validator script (`python3 -I`: row counts, required columns, totals) and list it in `Test:` and `Predicted paths:`; its exit code is the gate.
- A `report` file under the work folder has one accepted form, the absolute main-checkout path in all three fields (a relative `.work/` path is lost with the job worktree): `Outputs: <workspace>/.work/<stage>/<name>.md`, `Predicted paths: scripts/<validator>.sh, <the same path>`, `Test: cs-qrun -- bash scripts/<validator>.sh <the same path>`.
- `Inputs:` header (optional): files the task needs, relative to the workspace or absolute, or `tool:<name>` (on PATH or a repo script). `cs-plan check` fails when one is missing. An output of an earlier task of the same stage is written `after:task-N:<path>` and is not checked.
- Research task (`Type: research`): one tracked `Outputs:` path (`cs-plan task --type research --outputs P`); a dependent task names it in `Inputs:`. Scout on Haiku writes nothing; the driver commits the file.

## Per-file tasks and tools over data (`cs-plan check`, `cs-plan dryrun`)
- Decide per file: a Goal/Done saying "for each file decide ..." (phrases in configuration `PER_FILE_PHRASES`) needs an `Outputs:` line (one expected file or count per input), or a `Test:` that fails while a file is undecided (a phrase of `PER_FILE_CHECK_PHRASES`, e.g. `undecided`, `for f in`). Else `cs-plan check` fails.
- Tool over data: a task with a `Tool:` line, or a script in Predicted paths used with `--dry-run`/`--dry`/`--check`/`--preview`, needs `Dry run: <cmd>  # expect > N changes`. `cs-plan dryrun --stage S` runs each such line in a throwaway detached worktree of the repo HEAD and exits 2 when the first `<n> changes|updated|records|files...` count is not above N. Opt-in. For a tool the task creates, make the command a probe of the data (a `grep`/`jq` counting the records it will change).
- Ignored Predicted path (`cs-plan check`): a `Predicted paths:` entry untracked or ignored by git (existing or not, in the repo or a nested repo) is a problem line: the dev cannot commit it. Drop it or plan it outside the repo.

## No bump phase
When `pipeline.json` has `release_script`, never plan a phase or task for the version bump, CHANGELOG release entry or tag: `cs-plan check` rejects it. The finish step `version-bump` does it. Name the release in the Plan.md goal as `vX.Y.Z` (first 12 lines): that version is the bump target (`pr_ops._goal_version`); a version already at the goal gets no second bump. Without it the level (`release: patch|minor|major`) applies. Push, tag and republish stay behind the owner's word.

## UI and design jobs (grounded process)
A plan that adds a screen or UI flow follows this template in order. Each step is a task or named ops step, signed off before the next starts.

1. Entity glossary first: one table of entity, API route and screen per entity, read from `docs/ARCHITECTURE.md` and `docs/modules/` (the task-1 glossary). A screen with no entity or route is not planned.
2. Owner sign-off ops step on the glossary, before any screen is designed.
3. Journeys before screens: each user journey is written as steps over the glossary entities.
4. Screen inventory: per screen the data source, the controls and the exits. Check it with `python3 -I agent-pipeline/tools/ui_inventory_check.py`; a failing check blocks the task.
5. One connected prototype on shared domain sample data: every screen of the inventory is reachable from the others, and all screens read the same sample data.
6. Rendered review against the inventory: reuse the flows in `agent-pipeline/tools/pipeline/ux_flows.py` to walk the rendered prototype and compare each screen with its inventory row.
7. Owner sign-off gates: the phase does not close until the owner signs off the rendered review.

Phase gate: a UI phase that has no owner step or real-data run is not done. Its gate reason reads exactly: `gate: owner step or real-data run`.

## Data sizing and sharing (`cs-plan check`)
- Row-level sharing: in `Predicted paths:` a line-based data file (.jsonl, .tsv, .csv, .ndjson) may carry `(rows)` (the task edits only the rows or id ranges its text names) or `(mass)` (most or all rows change). Two tasks may run in parallel on a source or data file only if it is line-based and both say `(rows)`; else make one depend on the other.
- Task sizing: a hand edit over many rows is split into id-range tasks of about 60 rows each, none depending on another, each `(rows)`. `size:` warning (never fails) when a non-script, non-report task names 100+ rows, items, cards, prompts, answers, findings, sentences, ids, entries or questions.
- Prevent big shared data files: when a plan creates or restructures data, prefer several small files (per topic, unit or id range) over one growing file, where the loader reads a directory or glob. Do not impose it when the loader needs one file or the file is generated.
- Registry files (ids, lock, registry, edited, list names): each task adds only its own fragment file (`tests/<registry>/<task-id>.js|json`), which the registry's glob reads.
- Shared-path sharing: the `shared:` warning covers registry and data files too and never fails; see `orch-pipeline.md`.
- Affected tests: a path in `Affected tests:` must be a repo file, a bare name found under the repo, or a Predicted path of the task (`check_affected_missing`, `plan_check_task.py`). `cs-plan task --affected` adds its entries to the importer tests the tool computes; `cs-plan edit-task --affected` replaces the whole list.

## Levels and repair (`cs-plan check`)
- Each finding is marked `[error]` or `[advisory]`. An error blocks the plan: clear every error before the report, and the check must print `OK`. An advisory never blocks: fix it only when cheap.
- `cs-plan rewave` is removed. Order a task after the one it shares a Predicted source file with: `edit-task --id N --depends M` (the later task depends on the earlier one).
- `cs-plan check --stage S --fix` repairs the mechanical findings first, then checks. It removes no `depends` edge. Run the check again after it: a finding that stays needs a hand edit.

## Check-error fixes (`cs-plan check` prefixes)
Each check prefix and the fix. The prefix is the first word of the `cs-plan check` error.
- `regex-anchor:` a Test or Done grep with a regex, no `-F`, over a folder, a glob or several files, has no anchor (`^`, `\b`, `\<`, `\>`, or a full `path:line`), so a substring hit in any doc line passes. Fix: anchor it, use `grep -F`, or name one file.
- `publish-recipe:` a `PUBLISH:` line names a URL with no `publish` recipe in pipeline.json. Fix: add the recipe entry, or drop the line.
- `testrunner:` a bare `pytest` Test line does not import with python3. Fix: use the project's working form (`uv run --with pytest python -m pytest ...`) or name the test command.
- `openapi-pin:` a task adds an API route, and the OpenAPI pin test runs before the regeneration task. Fix: add a script step after each route task, or deselect the pin in the Test line.
- `mode-644:` (error) a Predicted script is tracked as 100644 and starts with `#!`, and its task file has no Mode line for it. Fix: add the Mode line the message prints (`--mode "<path> 644"`), or drop the shebang.
- `const-drift:` (error) a Done line sets an UPPER_NAME to a new string, a module-level assignment of that name in a Predicted file of the task gives a different string, and no line of the task quotes the old value. Fix: quote the existing value in the task, or use it.
- `reply-stubs:` (warning, never fails the check) a Goal or Done names a reply format change and quotes a reply marker (a backticked token ending in `:`) that a tracked test file holds, and the task neither predicts that file nor lists it in `Affected tests:`. Fix: predict the test file or list it in `Affected tests:`, so the task updates the stub it would leave red.
- `research-web:` a research task Goal needs web access, which scout lacks. Fix: split it into an ops-N step where the lead runs the researcher agent, and make the code tasks depend on that step.
- Public-words baseline: a hit whose key is in the baseline file is old, and `public_words.diff` (in `agent-pipeline/tools/pipeline/public_words.py`) leaves it out; only new hits count. Write the task's public-words Done against the new hits.
- Research cites: cite an upstream file by its full repo-relative path and the word `line`, as in `upstream/<pkg>/<file>.go line 87`. Never write a colon and a line number.

## Test lists and atomic config tasks
- A task that edits an agent file names `test_briefs_agent_files.py`, `test_agent_docs_rule.py`, `test_plan_reviewer_rules.py` and the size caps in `test_agent_rules.py` in its `Test:` line (the script derives only direct importers).
- A refactor fix task's Test line includes the import-cycle and facade-guard tests plus the importers that `affected.py` lists for its changed paths.
- A docs task that removes cites gives the leftover grep for both `:[0-9]+` and `,[0-9]+`, with a count of 0 in Done.
- A config change that makes suppressions unused (lint ignore, RUF100) is ONE atomic task: `ruff --fix --select RUF100` runs in that task. A task that needs a config line from a sibling has a `Depends:` edge to it.
- A task that adds a subprocess test or path text names `test_subprocess_env_home` and the home-path gate in its Done. `cs-plan check` fails a subprocess test task whose Done lacks the name (`subprocess-env:`).
- A Done test list is checked against the kinds of the rule it cites: a quoted test name is not a start check.
- A Done line that asks for the same test count as before gives the number or a commit hash; `cs-plan check` fails it otherwise (`done-counts:`).
- A Done line that asks for one commit or N commits names the stage branch; `cs-plan check` fails it otherwise (`done-commits:`).
- A derived test list in a bare copy states its exclusion rule or a named exclusion constant.
- A new suite-wide trap: run the old tests against it before the final run.

## Hub files and dependency placement (`cs-plan check`)
- Hub file: a file many tasks import or register into (package export file, shared test helper, registry list). Tasks that share only a hub file are not chained by `depends`: they run in parallel. One final task makes the hub edit and depends on all of them.
- hub-chain: a chain of 3 or more tasks linked by `depends`, each pair sharing only one hub file path; `cs-plan check` warns and names the tasks and that path. Fix: drop the chain edges and add the hub edit to the final task.
- Shared list file (`.ruff-baseline/`): each task deletes only its own lines. That is never a reason for a `depends` edge: add one only for shared code or a needed result. `cs-plan check` counts no path conflict there, the runtime starts such tasks side by side, and a merge or rebase clash in those files only is resolved by script. A task that rewrites a list (`(mass)` path, or a `--write` run) is ordered like any other edit.
- A part-one, part-two, part-three series over distinct files has no `depends` between the parts. Each part is its own task, free to start as soon as its `depends` are merged.
- Keep plans wide: a `depends` edge needs a reason a script can see (`plan_edges.py`), else it is the error `needless-edge:`. The reasons:
  - the two tasks share a Predicted source file (the check fails without the edge);
  - the later task names a source file the earlier one writes, on any line except `Predicted paths:`, `Affected tests:`, `Scope:` and `Depends:`; its `Inputs:` and `Needs:` lines may name any file of the earlier task;
  - its `Inputs:`, `Needs:`, `Pattern:`, `Test:` or `Done:` names a file or a symbol the earlier one makes;
  - the later task writes only tests or docs and the earlier one writes source;
  - a source file the later task edits already mentions a source file of the earlier one: its name after a quote, dot, slash or colon (`plan_edge_mentions.py`; the folder name for an index-style file). A name that many source files mention does not count (`EDGE_COMMON_SHARE`).
- No script removes an edge. The planner decides each `needless-edge:` edge: the need is real, so it names the file on `Inputs:` (the message prints one command with all files; it replaces the line) and runs the check again; or there is none, so it removes the edge with `cs-plan edit-task --id N --drop-depends M`. That command refuses an edge that has a reason, and it gives the task and every task after it an edge for each order that ran through the removed one and has a reason.
- An `Inputs:` line that names a file another task writes needs a depends path between the two, else the check fails (`input-order:`).
- A shared list (`.ruff-baseline/`) orders nothing: only an `Inputs:` or `Needs:` line that names it is a reason.
- `cs-plan task --before N` writes the new task's files on the `Inputs:` line of task N when nothing else there gives the reason, and prints `inserted task-M` also when the plan check then fails: do not run it again.
- Test files and docs files order nothing: tasks that share only those start together, and the merge rebases them or hands a conflict to the merge-fix step. A test file is what the test-file name rule and the patterns of `affected_test_cmd` both say; in a project without such patterns a shared test file orders like any other. A docs file is what the docs-only rule says. The plan check and the scheduler ask the same function. A `(mass)` entry orders any file.
- The finding is an error only in a plan whose planner was asked for the reasons: the planning dispatch (`cs-plan run`, a phase plan) puts the rule in the brief and, once the planner has reported, records `edge_reasons_asked` in the stage folder's `metrics.jsonl`. In any other plan (older, or written by hand) it is the warning `needless-edge-old:`.
- Edges to a manual step (`ops-N`) and edges of a started task are not judged. A Goal that names a file another task makes is only a warning (`goal-path:`).
- Never add an edge by layer (tests, docs, wiring) or by habit. The plan sets no width cap: starts are capped at runtime by `max_parallel_tasks` (`MAX_PARALLEL_TASKS_KEY`).
- ignored-done: a Done clause that needs a change to a git-ignored path is not planned. Name a tracked file for the change, or an `ops-N` step for the lead to run.

## Acceptance checklist
Plan.md `## Acceptance checklist`: one `- cmd: <one shell command> (expected result)` or `- eyes: <item>` line per end-state item. `cs-plan check` rejects a line with another tag, and a cmd with `cd`, `&&`, an env prefix or an absolute main-checkout path. After the final test the `acceptance` step runs each cmd through qrun from a fresh worktree of the stage branch, writes `.work/<stage>/acceptance.md` and lists `eyes:` lines as MANUAL for the lead. A failed cmd stops before `master-merged`. When the lead skipped every task of a phase and the phase left no work (no finished report, no commit of its files), a cmd that needs a missing file of that phase is reported as SKIPPED, not run, and the reviewer of the `eyes:` lines is told that the phase is out of scope (`acceptance_skips.py`); the checklist needs no edit. Auditors read the file and never run it.

## Scope boundary and Mode lines
- Scope boundary: a code task whose Pattern file is a shared module (a file the task does not predict) names its boundary in one line: `Scope: X only, do not touch Y`. `cs-plan check` gives a `scope-boundary:` advisory (never fails) when the line or a do-not-touch phrase is missing, and prints the line to add.
- The dev may still touch Y when a test or gate needs it, and names it under `Extra files:`.
- Mode: `cs-plan task --mode "<repo-path> <octal>"` adds one `Mode:` line per path (for example `tools/run.sh 755`). `cs-plan edit-task --field mode --value "<repo-path> <octal>"` replaces the Mode line of that path, or adds one. The merge sets the git index mode from the line.

## Stage PR title
The stage PR title type is `fix` unless the brief names `release: minor` or `release: major`; every pipeline stage is a patch release.

## Carried from earlier phases
A phase after the first starts from what the earlier phases left, not from the goal alone. Its TASKS.md has a `## Carried from earlier phases` section: each item carried from the earlier reports (FAIL, DEVIATION, DOCS-STALE lines), audits (FIXES still open) and earlier tasks is either a task of this phase or a `- not needed: reason` line. A DEVIATION (a file changed outside its predicted paths) is either owned by a task here or named as accepted. `cs-plan check` fails a later phase without the section, or with a bullet that is neither.

- Guard before data fix: a task that adds a validator warning or error (strict gate) must not merge before the task that fixes existing data. Put the data fix in the same task or in a task it depends on, else its merge batch goes red.
- Snapshot and "unchanged" specs: before writing "snapshot unchanged" or "queues identical", check the test fixtures for the setting the stage changes. If a fixture sets it, write "regenerate snapshot; every changed line must be the intended one".
- Content-change tasks (re-home, drop, rename ids): Done names the project's whole content test suite (command in TEAM.md or pipeline.json gates) and says to update each older test whose count or id assumption the change breaks. Why: a task that passes only its own tests goes red at the merge gate.
- Tasks that edit old content lines (tags, text, ids) name the project's invariant tests and any exemption helper in Done (the project lists them in TEAM.md). Why: the helper is part of the task.
- Content or rendering change: each such task names a real-data check in Done (a one-off smoke on the real course, or a content validator rule). A UI feature ends with a web-tester smoke at 390x844 (`Type: webtest` task writing a report a script validates: only PASS or FAIL rows). Give the web-tester 100 turns; name the exact screens to reach.
- A fix in a nested private course repo (workspace/<course>) is committed in that repo by the task, not left as a working-tree edit. Acceptance commands that run course tests call `bash scripts/course-test.sh <dir>`, never raw `node --test <glob>` (it lacks the kit root variable).
- A feature that starts from a prompt file gets its entries from the request: its backlog lines, and one entry `L0` for its other text (for the whole request when it lists none). A plan of one phase covers the entries of its goal only. Put the id of the entry in each task title when there are two or more.
