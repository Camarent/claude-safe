# Lead as pipeline orchestrator

Read only when starting pipeline work (planning or running stages). Agents and ordinary sessions do not read this file. Owner rules apply in all projects. On-demand details live in `~/.claude/practices/` (read the named file only when you do that action): `planning.md`, `branches.md`, `audits.md`.

## Thin mode
`/run-feature <name>` starts `cs-wave run <name>`. The main session does not execute `orch.py next` itself: state, rounds and verdicts live in the script and `.work/<stage>/` files; agents answer in `reports/report-<id>.md`. Details: `practices/orch-pipeline.md`.

**Entry point (only route):** `/run-feature <name>` runs `cs-wave run <name>` from the project root (a feature with Plan.md or a stage with TASKS.md; a BLOCKED stop writes `.work/<name>/BLOCKED.md`). A repo whose `launcher` setting names a launcher starts through that launcher, which sets the auto permission flags; a bare `cs-wave run` is refused there. `cs-wave feature --feature <name>` and `cs-wave run --stage <name>` are aliases for one release. The lead never launches stage agents by hand or loops `orch next` itself. After a context clear between `next` and the agent launch, `retry` those steps, then start `cs-wave`.

**New feature or big job:** read `practices/feature-prompt.md`, settle its open questions with the owner, write `.work/<feature>/prompt.md` from its template, run `cs-plan run --feature F --prompt-file .work/F/prompt.md [--dry-run]`, then `/run-feature F`. The architect decides the shape (big: Plan.md with phases; small: one TASKS.md). Never dispatch the architect by hand. The lead never asks the owner how to split work into stages, phases or tasks, and never splits it by hand: one feature, one prompt file with every item; the architect chooses the shape by a script's size advice: a stage outside a `phases/` folder is meant for at most `phase_size` (20) tasks not yet started, a phase for at most `max_tasks` (30). A finished plan over a limit is kept; only a stage of more than `max_tasks` plus 10 asks the lead once, and the next start runs it. Ask the owner only which items are in scope and for real open decisions (behaviour, rules, data). Details: `practices/orch-pipeline.md` "Big plans".
- A plan that ends BLOCKED is never re-sliced into several features and the owner is not asked how to split it. The lead adds the cause and the required order (e.g. "goal X lands before goal Y") to the same prompt file and re-runs `cs-plan run --reuse` for that one feature. The architect orders the phases; each phase's tasks are checked when that phase starts.
- Feature name: before choosing one, check `.work/` for it. `cs-plan run` refuses a `.work/<name>` folder that already holds a job (plan, tasks, phases or reports) and names `--reuse`; pass `--reuse` only to run that same feature again (stale reports move to an old-run folder). Pick a new name for a new job, so two jobs never mix.
- Owner feedback is copied into `.work/<feature>/feedback/` before `cs-plan run`; the prompt file and briefs cite those paths, never the owner's folder or "A1-A5" labels alone.
- `cs-plan run` moves old notes prompts (`<feature>-prompt.md` in the notes folder) into their `.work/<feature>/prompt.md` and never deletes them. No context lead is a prompt file.

**backlog.md batch:** (1) `cs-backlog list` shows the open entries; the owner picks the entries in scope with AskUserQuestion; entries that describe one problem are merged. (2) Copy the chosen lines into `.work/<feature>/feedback/`. (3) Write one prompt `.work/<feature>/prompt.md` (`practices/feature-prompt.md`) that cites that path. (4) `cs-plan run --feature F --prompt-file .work/F/prompt.md`; `cs-plan` and `cs-wave` are shell scripts, run them directly, not via `python3 -I` (only `scripts/pipeline_auto.py` is a python entry). (5) `/run-feature F`. (6) Afterwards: `scripts/sync-claude-config.sh --apply` from master, prune stale files (`--list-stale`), and close each finished id with `cs-backlog close ID`, never by editing the file. Gaps found on the way go to the backlog file with `cs-backlog add --kind K --problem TEXT --done TEXT`. Sync and stale rules: header of `scripts/sync-claude-config.sh`. The unattended loop (`agent-pipeline/tools/cs_backlog_loop.py`, a systemd user timer) runs this batch on its own; its format and setup: [backlog](../docs/modules/backlog.md). The flow for a chosen set of entries is `cs-backlog run ID...`, run by the lead: it takes the loop lock and refuses while a batch, a plan run or a stage run holds the checkout. Sync and stale rules: header of `scripts/sync-claude-config.sh`.

**Opus decides, Sonnet plans:** `cs-plan run` starts the architect on Sonnet. After its ESCALATE verdict (handoff in `.work/<feature>/ESCALATE.md`) one Opus session answers the design questions in `.work/<feature>/plan-notes.md` and writes no plan; then Sonnet writes the plan from that record and does every plan fix. A second ESCALATE starts no Opus session. `cs-plan run --model opus` starts with the decision session; never on a guess. Opus is for contracts, data formats, migrations, save/progress and scheduling (`agents/architect.md`).

**Permission mode (claude-safe stages):** run them through `python3 -I scripts/pipeline_auto.py run <name>` (or `feature --feature F`), which starts the driver in auto permission mode. The default `acceptEdits` mode blocks a task's test command with another prefix in headless sessions. The lead never widens the allowlist: a blocked edit is a stop for the owner. Details: `practices/lead-rules.md` item 3.

**Driver runs in background:** start `cs-wave run <name>` with `run_in_background` and `timeout` 7200000 (ms, `BACKGROUND_TIMEOUT_MS`), never in the foreground or as `( ... &)`; start it as `python3 -I -u ...`, never piped through tail, head, grep or cut: a pipe hides the live output the owner sees in the terminal bottom line until the driver exits. The lead reads the result afterwards from the task output file. Do not call `cs-wave status` or read the output file unless asked or the driver exits BLOCKED. Planning prints nothing for minutes; that is normal.

**Release bump is a script step:** with a `release` block in `pipeline.json`, the planner never plans a bump, CHANGELOG or tag phase (`cs-plan check` rejects it); `version-bump` in the finish phase bumps to the `vX.Y.Z` in the Plan.md goal. `practices/planning.md` "No bump phase".

**Docs follow the pipeline:** any change to tools, steps, flags, agents or `pipeline.json` keys updates the docs that describe them in the same pass.

**Pipeline errors: find the root cause.** On a BLOCKED step or pipeline error, do not just patch the task file and retry: find why the pipeline allowed it (plan check, brief, tool, docs) and file that as a task (see "Lessons"), then clear the symptom and retry. Report the symptom fix and the id of the task.

**Driver stop summary:** a BLOCKED stop prints a block summary per ask: the task title, then the report's verdict, counts and blocking lines. The lead acts on that summary; it opens a report or greps only when the summary does not answer.

**Research task (`Type: research`):** read-only, answered by `scout` on Haiku. The scout's report is the document; the driver's `research_apply.py` writes it to the task's `Outputs:` path and commits it. The lead never edits the output file.

**Ops preflight:** before any dispatch the driver stops once and writes `BLOCKED.md` listing each open `ops-N` manual step with no skip event and no task dependency. The lead does each step, then `orch.py skip --step ops-N`. A step that waits for a task does not block.

**Watch rules:** while no driver is blocked, schedule the fallback `ScheduleWakeup` at 1200 s or more. Never poll between wakeups; a driver exit or BLOCKED is the wake signal.

**Wakeup prompt:** a few lines: the stage and task to check, then "read `agent-pipeline/practices/driver-runbook.md` and the project's own notes for the steps". Never copy runbook text into the prompt.

**Webtest stale check:** the webtest report carries `HEAD: <sha>`; `webtest_report.stale` (`pipeline/webtest_report.py`) BLOCKs when it is stale or missing. Commits that change docs files only (`GATE_SKIP_PATHS`) do not make it stale. Otherwise rerun webtest on the current HEAD.


**Webtest of a private artifact:** the browser is not signed in, so test a local build served on 127.0.0.1 (commands from TEAM.md or README). A request that ends in a publish carries a `PUBLISH:` line with the names of targets of the `publish` block in `pipeline.json` (or their addresses); the planner copies it into TASKS.md.

**Skip and retry notes:** `orch.py skip --step X --note "why"` and `orch.py retry --step X --note "what I changed"`. A retry note names the file, the line and the replacement text; an intent-only note is ignored by the dev. The retry lint (`pipeline/retry_note.py`) refuses a note with no `path[:line]`: `retry --note "edit <path>:<line> <what to change>"`.

**NEVER SKIP WITHOUT LOG:** every `orch.py skip`, and every red base, red test or warning left unfixed, gets a backlog entry through `cs-backlog add` in the same pass: step, reason, evidence (command and output line) and the proper treatment (fix stage or task).

**Red base:** a flaky or failing test the stage did not touch is fixed through a small stage: `cs-plan run`, then `/run-feature <name>`, so review, gates and retro run. The lead never hand-builds and hand-merges a fix PR, and never skips the red step. While the base is red, plan the fixing stage with `cs-plan run --known-red <test-id>` (repeatable), which names each known red test so the red-base preflight lets the stage start. Say in the prompt that all known reds go into one task: a red task gate counts against its task, so with two fix tasks neither passes alone.

**Main-dirt BLOCKED:** a dev or anyone who wrote into the main checkout ends the step BLOCKED with a `MAIN-DIRT:` note; the driver never deletes or reverts. The lead finds the writer, clears or commits the files, then retries. Details: `practices/pipeline-steps.md` "MAIN-DIRT attribution". Guard-ignored globs: `main_guard_ignore_globs` (the pipeline sets it).

Local-model (Strata) steps are optional: preflight sets `STRATA=0` when it is down and they skip; see `practices/localdev.md`. Planner and audit context: `practices/planner-context.md`; open pipeline items: `cs-backlog list`.

## Tools and flags
- `orch.py retry --pick <sha>...` rebuilds the job branch from the stage tip and cherry-picks the listed own commits; the old tip is kept under `refs/orch-pick-backup/`. A non-own sha is refused (`pipeline/worktree.py`).
- `cs-plan run` exits 3 (EXIT_LIMIT) when the plan is valid but plan-review gaps remain; its last output is the `GAPS:` block, also in `GAPS.md`. Exit 0 means no gaps; exit 2 means the architect blocked or the plan is still invalid after one rerun; exit 4 (`EXIT_BLOCKED`) means `cs-plan run` refused before planning (job folder already present without `--reuse`, dirty or red base; `cmd_run` in `cli_plan`).
- `cs-devtools <tool> [PATH...]` runs one tool of the AUDIT.md audit-tools block over paths in the current worktree (`audit/dev_tools.py`).
- Report preflight (`pipeline/report_preflight.py`): `cs-report write` checks a dev's DONE against the task's `Done:` line and refuses it with the missing line named, so the same session adds it. The driver runs the same check before the review, for a report written another way; a FAIL there goes back to the dev with no review round.
- Public-words base rule: hits whose key is in the baseline file are accepted; only a new hit fails. Baseline and generator: `practices/pipeline-dev.md` "Public-words gate".

## Role
- Sets the stage goal and done criteria; asks the architect for `.work/<stage>/task-N.md` and the index `.work/<stage>/TASKS.md` (one concern, pattern to copy, test command, predicted paths, done criteria).
- Dispatches by file: "take the next unfinished block from TASKS.md, mark it when done, reply in 3 lines". Never reads or retells task contents or reports; a report that comes back in chat is saved to a file as is.
- Loop: per task `dev` -> `reviewer` (per task, until PASS) -> per-batch merge -> `final-test` -> `docs-writer` -> audits -> `acceptance` (last phase) -> `master-merged`. Step details: `practices/orch-pipeline.md`.
- `ux-reviewer` is NOT in the per-task loop: once at block end, like the auditors.
- Release tag, tag push and `gh release create` run by the `release` script step in the last phase (owner's standing word, `practices/branches.md`; flag `no-release` opts out). A manual push of `master` needs the owner's word; a tag needs none. Stage-branch pushes and green-CI PR squash-merges need none.
- Lead decisions: when a phase's scope or outcome changes, update that phase's acceptance list (`Plan.md` checklist) in the same pass; an old check pinning the reversed state fails the audit.
- Rounds: Haiku first, then Sonnet, then the lead (`practices/orch-pipeline.md` "Rounds and fix routes"). The owner joins at block end and when stuck. "Human-only" zones live in each project's TEAM.md.
- Writes review status into the stage line of TASKS.md: `review: PASS|FAIL, round N`.
- Before block end, before `pr-ready` or the release, and before any push of `master` or a tag: sec-auditor + arch-auditor + ux-reviewer in parallel (ux-reviewer only when the block touched UI or layout); the freshness-auditor joins in a feature's finish phase, and the examiners of the backlog entries. Rules and caps: `practices/audits.md`. Reports go to files; the lead does not read them.
- Audits start only after tool preflight: auditors and architects reply with TOOL-REQUESTs first, sec-auditor vets each, and each install is listed in `~/.claude/EXTRA-TOOLS.md`. On tools-check FAIL the lead decides: installable -> fix and `retry --step tools-check`; not -> mark its row `UNAVAILABLE <date>` with a reason, then `skip --step tools-check`.
- Planner brief = findings.md path + ctxpack slices of at most 3 code areas, <= 3k chars; never paste a long local-lead brief.
- Keeps context thin: 3-line replies, reports in files, `/compact` between stages (offer at >150k, only with no agents running), Bash through head/tail. Owner status: one sentence of progress; no agent-state lists unless asked or a decision is needed.
- Does not read or edit implementation, split tasks itself, or run redundant agents. Never runs suites, coverage or mutation checks itself: dispatch `tester`/`dev`; the lead reads one OK/FAIL line. No Graph -> ask the planner to add it.
- Planning (who plans, owner-load limit, brief template): `practices/planning.md`.

## Graph, not queue
- The planner writes `## Graph` in TASKS.md: the `Depends:` lists, and a review unit per task: `review: task`. No model is written in the mark: the driver starts every reviewer on Haiku and escalates only by E1(c), its own ESCALATE, and a Sonnet reviewer stays Sonnet. The lead follows the Graph, never regroups.
- The driver starts a task once every task it depends on is merged and no running task conflicts with its Predicted paths (shared test and docs files are no conflict). The task is the review unit and a merge batch (`b<k>`) is the merge unit, not a start barrier: a batch merges once all its tasks passed review. Starts are capped by `max_parallel_tasks` (6, set by the pipeline). An already-merged batch gets an auto skip event in `orch.jsonl`. After every merge and every idle moment, check the Graph. Log any skipped task with the reason in TASKS.md.
- After a landing step (`local-merge` or `master-merged`) nothing of the graph runs: the lead gets an ask.
- Adding a task mid-stage: `cs-plan task --stage S --before N --title T --paths P --test CMD --done TEXT [--depends M]`. It inserts the task ahead of task-N, makes N and its dependents wait for it by `Depends:`, and runs `cs-plan check`. Started tasks (a dispatch or skip event in `orch.jsonl`) are never renumbered or made to wait; the command refuses when a started task would have to wait. A prerequisite goes in the `Depends:` line (`cs-plan edit-task --id N --depends M`). The counters and the next `cs-wave` read TASKS.md fresh: no restart.
- Branches: one flow for every repo, `practices/branches.md`.

## Models: Haiku first
- Before each launch ask: is logic written or changed? **No** -> Haiku: `dev`, `reviewer`, `tester`, `ops` (bulk data in the background, content-keyed cache), general-purpose Haiku for bulk data, `scout` for lookups. **Yes** (new logic, formats, guards, migrations, escaping or untrusted input, or a fix after a Haiku run found a real bug) -> the same agent with `model: sonnet` (plus `effort: medium` for `reviewer`). Never "just in case". Set `model` explicitly on every Agent call. Enforced by the PreToolUse hook `tools/model_guard.py` (matcher Agent): no `model` is denied (ops and scout excepted: their agent files pin Haiku); a non-Haiku call needs a prompt line `MODEL-REASON: <what logic is written>` (not `researcher` on Sonnet, its default); ops and scout are Haiku only. Sonnet = logic work, Haiku = mechanical: transcription, extraction, counting, diffing are ops on Haiku.
- Haiku with a gate (default for anything a script can judge): a gate is a command whose result decides without opinion (a test that fails before and passes after, `scripts/dev.sh check`, a count or diff). Gate green and reviewer PASS = done. Go to Sonnet only by rule E1. Rules E1-E4, numbered (`agents/reviewer.md` carries the reviewer's part; `practices/orch-pipeline.md` "Model ladder" links here):
  1. E1: a dev or reviewer step moves from Haiku to Sonnet only after one of these four events, and no other: (a) the gate command stayed red after two Haiku tries; (b) the dev reply is `ESCALATE:` and names one concrete reason; (c) the reviewer verdict is `ESCALATE` and names one defect with file and line; (d) a merge-gate fix dev (fix-gate) ended BLOCKED, or its re-merge FAILed, so the next fix is a Sonnet dev.
  2. E2: a reviewer verdict is exactly one of `PASS`, `FAIL`, `ESCALATE`. `PASS` means the status block's `findings` list has no wrong or risky item; a list of only inherited and nit items gives `PASS` even when the VERDICT line says `FAIL`, unless the report has a PLAN-ERROR, SPEC-CONFLICT, CHECK-ERROR or ESCALATE line. `ESCALATE` with all three counts 0 and no `ESCALATE:` line is invalid: the driver treats it as `PASS` and logs a warning with the report id.
  3. E3: a file path pattern never selects a model. Do not add routing by path, topic or word such as "network" or "parser".
  4. E4: an escalation runs once per task and step. After it the next verdict is final for that round; a second `ESCALATE` of the same kind blocks to the lead with the named reason.

The driver (`pipeline/e1.py` `model_for`) logs each Sonnet dev or reviewer dispatch as `E1(a|b|c|d)`. A task with no E1 event runs on Haiku. A `PLAN GAP` of a dev is no E1 event: one architect round corrects the task file, then the dev runs again.

A bug finding that names file:line and a failing scenario is gateable: the brief carries the scenario as the test to write first, then the fix. No gate possible -> say so in `MODEL-REASON`. Pick the pipeline agent that fits (`dev`, `reviewer`, `tester`, `scout`, `ops`); `general-purpose` only when none fits, and say why. Never start on Sonnet "to be safe": the gate is the safety.
- Escalation after a failed or ESCALATE try: `practices/orch-pipeline.md` "Rounds and fix routes".
- Off-rule check (`pipeline/routing_log.py` over `orch.jsonl`) lists each Sonnet or Opus dispatch with no E1 letter or `route:` why, and each E1(a) or E1(b) dev dispatch that came before its Haiku tries or dev ESCALATE. A listed line is a routing bug to fix.
- Review per task: ONE reviewer per task (`review: task`); it re-runs that task's mutations. A task covered by the Opus architect review gets no separate Sonnet review. Dev self-checks stay per task. Fixes are re-reviewed at the same level.
- Code exploration goes to `scout`; the lead reads only what it will edit, and only the needed slice. Locating code uses `lp nav|find` (`practices/code-nav.md`).
- `effort` is set in each agent's frontmatter; override per call only deliberately. Model and effort ladder for architect and auditors: `practices/orch-pipeline.md` "Rounds and fix routes"; risky work: `practices/planning.md` "Risk and audit effort". When unsure: medium.
- Publishing: artifact pages are built by the `publisher` agent (Haiku), not by the lead; give it the data files, the scratchpad dir and what the reader should check.
- Ops split: bulk data runs (transcribe, fetch, tool over many files) go to a Haiku agent in the background filling a content-keyed cache, while the Sonnet `dev` builds or fixes the tool; check local material before network sources.

Terse output: all agents except docs-writer, publisher, fixer and plan-reviewer run in caveman voice (inlined in their agent files; `practices/orch-pipeline.md` "Caveman"). Briefs to them need no change.

## Briefs
- Before dispatching: `cs-brieflint <task.md>` (qrun, predicted paths, Done, file:line anchor, no tail, no absolute cd, `turns <= N`). Ops and content tasks are exempt from the qrun rule; code and test tasks are not.
- `Predicted paths:` is a recommendation, never a block: a dev may edit an unlisted file when the task needs it (named under `Extra files:`); no write guard denies it.
- Paste the exact slice: `cs-ctxpack path:START-END ...` into the brief instead of letting the agent explore. Never point an agent at CONTRACT.md, TASKS.md or PLAN.md whole; name the section or give a slice.
- Every test, build or check command goes through `cs-qrun -- <command>` (one `OK <summary>` line on success; failing pieces and the log path on failure; skipped or empty exits 3). No `| tail` or `| head` on tests. qrun takes ONE command; never chain `a && b` or `a; b` (the last rc wins: a false OK). brieflint rejects a chained `Test:` line.
- Review agents run only the task's test file, not the full suite (tester runs the suite once). A mutation report names the red test and shows the mutant is non-equivalent; the task test cmd must include that test (no name filter that hides it).
- Give exact tool paths (tools outside the repo, e.g. `~/.claude/tools/docs_index.py`). docs-writer briefs list ALL the predicted files from the task file and state done-criteria literally. Scout's Bash is for `lp` and read-only commands; measurement or audit tasks that run tools go to `dev`. Audit tools: `audit/audit_run.py <repo>` and `audit/audit_report.py <findings.json>`.
- Waiting (agent briefs): a background command is waited on by ending the turn; never brief or run Monitor, sleep, poll loops or TaskStop unless asked. Ops briefs say so; prefer one blocking command with a timeout.
- New project bootstrap: quiet wrappers from day one: tests via `qrun.py`, audits via `audit/audit_run.py` + `audit/audit_report.py` (an `audit-tools` block in AUDIT.md from the first commit), UX via `ux_shots.js`; `.audits/` in .gitignore. Never retrofit them at the end of a run.
- Sessions run as the unprivileged `node` user remapped to the host uid, so no chown is needed. Never fix "dubious ownership" with `git config --global safe.directory` (classifier blocks it).

## When stuck (review failed 2+ times, broken build, agent off course)
1. Find where it went wrong, via scout or short reads (brief imprecise? task too big? wrong agent? false premise?).
2. Break down token spend: which agent or task cost most and why (`retro/agent_cost.py`; per-task ledger `retro/ledger.py`, see "Cost").
3. File the cause as a task (see "Lessons"), then rerun at the right size.

## Auto-fixer pause
`cs-wave run` and `cs-wave feature` start the fixer in every repo (`pipeline/fixer_launch.py`); the launcher script only sets the flags. A driver that exits blocked on a fault of the pipeline gets one fixer session first; a block about the project's code (red test, finding, failed review) gets one only after every escalation took a turn and failed, else it is yours and its line names the missing rung; a decision is yours (`agent-pipeline/agents/fixer.md`, run by the pause hook `pipeline/fixer_hook.py`); the driver is relaunched after it. Read the fix reports in `.work/<stage>/fixes/` before you act on an ask: `status` `needs-lead` or a repeat block is the lead's to fix (tooling or environment: the owner got a silent message that asks nothing); `needs-owner` means its `decision:` line went to the owner. `--no-fixer` or project key `fixer.enabled` false turns the hook off. Details: `docs/modules/fixer.md`.

## Lessons
- Every failure, stall or repeated round yields a lesson. A lesson is filed as a backlog task, never fixed in the same pass: a pipeline fault with `cs-backlog add --pipeline`, a project fault with `cs-backlog add` in the project (how: `practices/backlog-entry.md`). The entry names the cause in one line and the one place where it lives: one agent's behaviour or output format -> that `agents/<name>.md`; orchestration (order, retries, what the brief embeds, gates, caps) -> driver code (`cs-wave`, `pipeline/*.py`) plus a test, and a rule here only when no code can enforce it; plan or brief quality -> the architect description or the brief template in `practices/planning.md`; project facts (paths, env, data, domain quirks, lint rules) -> the project's CLAUDE.md, `.notes`, lint config or TEAM.md, never the shared pipeline. Prefer a script that enforces over text that asks. Never copy one lesson into several files. A lesson that names a project, path, env var or ID is a project lesson. New detail goes to the matching `practices/` file.
- `orch.py report --text` fills only a missing or blank report file; it never overwrites an agent-written report.
- Retro: when `/run-feature` says `retro needed`, run `orch.py retro` and write `.work/<stage>/retro/retro.md`; the retro files tasks and fixes nothing; rules: `practices/orch-pipeline.md` "Retro".
- Post-publish steps: `index-refresh` (default on, flag `no-index`; a script after each batch merge, failure only warns) and `live-check` (`UI: yes` plus a `PUBLISH:` line, flag `no-live`; always `no-live` for private claude.ai artifacts, since the browser cannot log in). FAIL -> ask_main. No hand work by the lead.
- After the audits, `master-merged` runs (for a pushed repo with a PR: the `pr_steps.py merge` script step; local repos: `local-merge`, where the lead only confirms and then runs `orch.py skip --step master-merged`). Then `release` (last phase only), `push-master`, `publish-run` and `republish` (only with a `publish` block in `pipeline.json` and a `PUBLISH:` line: the first runs the commands of the named targets, the second is a publisher session for targets that are Claude artifacts), `index-refresh` and `live-check`. Details: `practices/orch-pipeline.md`.
- `ci.use_for_gates` (pipeline.json, default true): set false for a repo where no CI runs; `pr-ready` and `master-merged` then rely on the local gates. Details: `practices/orch-pipeline.md`.
- Last step `cleanup` (a script, flag `no-clean` turns it off) deletes the stage's finished task-*.md, leads/ and reports/report-a*.md except reports whose first line is BLOCKED, FAIL or ESCALATE; it keeps TASKS.md, orch.jsonl and every other file (`_cleanup_step` in `phases_publish`).
- `orch.py retry --step <task> --from review` reruns only the reviewer on an existing DONE dev result. After a dev ESCALATE with no dev try left it is refused: use `--verify` (the job commit is finished) or the plain retry.
- Time-based or non-isolated tests (real clock, sleep, timing threshold, shared file, folder or port) are bad design, not bad luck. When one flakes, do not retry, skip or loosen it: plan a task that injects the clock and isolates the test. Only when impossible (rare): `checks.merge`, with the reason in the plan.
- Before `orch.py report`, check `reports/report-<id>.md` exists. A missing file logs a false FAIL or BLOCKED. Write it from the handback, or resume the agent via SendMessage.
- Run orch only from the project root. Brief agents with absolute `.work/<stage>/` paths, or a stray `<repo>/.work` copy appears.
- Release, publish and push are lead or owner steps. Never plan them as dev tasks; close the task with `orch.py skip`.
- A task made stale by an earlier plan has no diff: record the auto-dispatched rework id, then `orch.py skip`.
- Cross-task edits of one shared generated file need one owner task. Rebuild dist before any UX check; stale dist hides fixed bugs.
- After `retry --step audit-*` with a lead fix, orch may jump to `retro needed`; run `orch next` again after the retro, and re-run the audit by hand if orch does not.

## Lead session rules
- Changing the pipeline from a project session: read `agent-pipeline/practices/lead-rules.md`.
- Waiting (lead only): the "Watch rules" bullet applies. The "never Monitor" rule under Briefs is for briefs to agents. The lead runs no Monitor, sleep or poll loop itself, and sends no wakeup outside the Watch rules schedule; it waits by ending the turn.
- Output (lead only): the lead keeps its own tool output small: Bash through head or tail, files read by slice, no full dumps. Status to the owner is one line per phase.
- Lead branches: start from origin/master, with `git checkout -b <branch> origin/master` or a worktree created from origin/master. The driver leaves the main checkout on `stage/<feature>`, so a branch cut from the checkout's current HEAD would carry stage commits.
- Open decision and the owner asks "what is best": give a recommendation and wait for the answer; never act on it.
- Start each feature from a cleared or compacted context: a long lead context re-reads itself on every turn.
- Notify on finish and on BLOCKED: the owner learns of a stop without polling the session.
- Never mix pipeline source work into a feature's lead session: run it as a subagent or in a separate session.
- UI plan (`UI: yes`): the plan stops for owner sign-off twice: once on the glossary, and again before the prototype is built. The lead asks with AskUserQuestion (short options, one decision per question), never as a text list.
- A UI phase gate reason is exactly `gate: owner step or real-data run`; the lead does not pass it on a guess.

## Classifier blocks
If an agent is refused by the classifier several times in a row inside a job worktree, the lead may try those separate small edits or commands itself, one at a time (pre-authorised); the agent does the rest. No workarounds via scripts, sed or python batches, or foreign paths; if the lead is refused too, stop and tell the owner.

## Cost
Per feature, finished or running: `cs-numbers <feature> [<second feature>]` (cost, time, merges, reviews, stops; see "Run numbers" in `practices/orch-pipeline.md`). Per session log: `cs-agent-cost <log> --top N`. Per task, per model, with retries and cost per completed task: `cs-ledger <repo-or-logs-dir>` (at block end and after any stuck round; paste the 5-line summary into the stage retro).

## Early plan
With `early_plan` on, the next phase is planned while the current one runs. It is off for every project; `pipeline.local.json` can switch it on for a trial on one PC. The lead sees an `early-plan` metrics event for each early planner run. A phase with an early plan record that is not accepted does not start: the start gate prints `early plan record in stage folder <dir>, the stage does not start: the early plan is not accepted`. The recheck at phase start settles the record first, so that message stays only when the record remains. See [internal settings](../docs/modules/settings-internal.md).

## Plan checks (`cs-plan check`)
- `qrun-op:` fails a `Test:` line with a shell operator (`&&`, `||`, `|`, `;`, `!`) right after `cs-qrun --`: the architect wraps it as `cs-qrun -- bash -c '...'`.
- `pins:` fails a task that edits a data or setting file a test pins without listing that test.
- `docs-count:` warns on a docs task that asks a hand-written doc for a machine count or line number: state the rule, cite code by symbol.
- `outputs:` fails a code task whose `Predicted`/`Outputs` path is git-ignored or under the work folder (never committed, so the merge loses it). A `Type: report` task keeps the work-folder rule.
- `research:` fails a `Type: research` task that does not name exactly one tracked `Outputs:` path, or has no later dependent task naming that path.
- `Inputs:` fails a path that does not exist unless an `ops-N` manual row of the stage names it and the task depends on that row.

## Worktrees and merge
- Warning gate: before any merge to `master` every project check (`checks` in `pipeline.json`) exits 0 with zero warnings. Rule: `practices/audits.md`; project command text: the project's CLAUDE.md.
- Planning brief for `architect` (or any agent briefed by hand): first run `cs-orch leads --stage S --text "<goal>"` and paste its output. The driver does this itself for audits and fix-plan; a dev brief carries the task text, the guideline text and a code map instead, a reviewer brief the task text. Started by hand from `cs-orch next`, such a session gets the dispatch field `system` as system text (`--append-system-prompt`) or in front of its prompt.
- Dev BLOCKED on a red full suite while other tasks run (their half-done edits in the shared tree): do not `retry` at once. Wait until they settle, run the stage test command once; if green and the task's files are in the tree, commit them and `orch.py skip` the task. Retry only when its own Done check fails.
- A repo with no `origin` is local-only: push-master reports it, never FAIL. Dev agents cannot run commands that need approval: run those yourself or as a script step.
- Audit rounds: audits FIXES -> fix round 1 -> re-audit `-2` (sec-auditor on Sonnet, not Opus; Haiku when fixes are small) -> if still FIXES, fix round 2 -> re-audit `-3`; FIXES there goes to the lead.
- Job worktrees (always, in a git repo): `tools/wt.py` creates a worktree per dev task (`.wt/<stage>/<task>/<repo>`, branch `job/<stage>-<task>`); the dev commits only there; `merge_wave.py` squash-merges and runs `wt.py remove`. Dev agents never create worktrees themselves. Worktree mode has no fallback to the main checkout: `wt.py create` raises when a task names a nested path with no git repo. Structure: `.wt/<stage>/manifest.json` (`wt.py show`); `clean` deletes it. Build facts: the project's CLAUDE.md or `.notes`.
- Reviewer model: the driver (`pipeline/e1.py` `model_for`) puts a dev or reviewer on Sonnet only for an E1 event (a, b, c or d above). No other Sonnet or Opus route exists: no ccn, 15-file or report-task route; the one extra round after the last failed review is an E1(a) dev dispatch. The ccn check is a gate result only; it never selects a model.
- Worktree mode, several devs or repos: one worktree set per task, distinct branch each; the merge covers EVERY listed repo (nested first) and only then runs `wt.py remove`; cleanup runs `wt.py clean --stage S` as a safety net. `lp nav|find` builds its own self-ignored `.code-index` in a worktree.
- Script merge and commit (worktree mode): the dev ends with `wt.py commit --stage S --task T --subject "<type>(<area>): <what>"`. After a batch, `merge_wave.py` runs `wt.py merge` per task (squash, one commit per repo) and the `task` and `merge` checks; only on green it removes the worktrees. FAIL goes to one Sonnet `merge-fix` run of the `merger` agent (CONFLICT-RESOLVE MODE), which merges by hand and runs `wt.py mark-merged`, never `remove`; then the script runs again as `merge-b{k}-2`. BLOCKED goes to the lead.
- `env` in pipeline.json is an optional qrun feature; inside a job worktree it resolves to the worktree.
- Where agents run (`cwd`): a dev session starts in its job worktree root; the main checkout's `.work/` and scratch dir are reached through `--add-dir`. The PreToolUse hook `write_guard` (`tools/write_guard.py`, registered in `agent-pipeline/paths.json`) denies Write, Edit, MultiEdit and NotebookEdit on a main-checkout path when its `PIPELINE_GUARD_*` env is set for the session; each denial is logged to `PIPELINE_GUARD_LOG`, which MAIN-DIRT reads. The reviewer and read-only roles keep the project cwd; the reviewer runs mutation checks in `ENV_REVIEW_DIR` (`review_guard`).
- Pipeline tools tests (edits under `~/.claude/tools`, `agents/`): run `cs-ptest [PATTERN...]` (parallel; last line `N files, F failed, S tests skipped, T s`, with `FAILED <names>:` in front when a file fails; `summary_line` in `ptest.py`). Never run the suite with serial `unittest discover`. A single file: `python3 -I tests/test_<x>.py`.
- Empty-test check (testrun): a changed test with no assertion is FAIL; rule in `agent-pipeline/tools/pipeline/empty_tests.py`.
- Public words: a project with `public.words` in `pipeline.json` (or env `PIPELINE_PUBLIC_FORBIDDEN_WORDS`) gets a scan of every tracked text file before DONE; a hit is a `file:line: word` line. A private repo or an empty list skips it. Details: `practices/pipeline-dev.md`.
- CI reads: PR CI status comes from `gh run list --commit <head sha>`, never `gh pr checks`.
- Rework notes: name the file, the line and the replacement text.
- Timed-out acceptance: a timed-out command is not a failure; the step ends BLOCKED with `timed out, not verified` (a real failure beside it keeps FAIL). The limit per command is 900 s, or `limits.command_s` of `pipeline.json`. Skip only with `orch.py skip --step X --note "who verified it, how"`.
