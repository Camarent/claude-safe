# Thin pipeline: cs-plan run (entry) -> cs-wave (loop) + tools/orch.py; the main session does NOT run the loop, cs-wave does

Changing the pipeline code itself (tools, tests, layout, checks): read `practices/pipeline-dev.md` first; open work is listed by `cs-backlog list`.

Goal: the lead's cost is turns x context. The main session is a thin executor; `orch.py` (no model calls) decides everything; agents talk through files. Only the main session talks to the owner.

## Who does what
| part | can do | cannot do |
|---|---|---|
| main session (`/run-feature <stage>`) | run `orch next`, start the printed agents in ONE message (parallel), run `orch report --id` per agent, print start / finish / needs-main lines | decide, read files, summarize, relay agent output |
| `tools/orch.py` | depends graph, merge batches, rounds (2 failed reviews -> `ask_main`), Haiku->Sonnet escalation, request validation, budgets, prompts, verdicts from the report's first line `VERDICT: X` | judge free text (unclear = safe verdict BLOCKED/FAIL) |
| agents | as their definitions; use `lp` for code search; write `.work/<stage>/reports/report-<id>.md` (first line `VERDICT:`) and reply `REPORT <id>` | talk in chat |
| main session, outside `/run-feature` | anything else: plan, write requests (`requests/<nn>-<name>.json` + brief) for extra agents, ask the owner when `ask_main` fires | |

## Run

Map of every step and tool, from `cs-plan run` down to one task: `practices/pipeline-graph.md`.
Every job starts with the planner, never with `/run-feature`:
1. Write the request to `.work/F/prompt.md` (goal, decisions, out of scope). Run `cs-plan run --feature F --prompt-file .work/F/prompt.md [--model opus] [--dry-run]`. Then ONE architect session decides the size and writes the plan only through cs-plan commands, never by hand; then `cs-plan check`. Exit 2 = blocked or invalid plan: back to the lead.
   - `--model opus` only when the lead knows ahead that the request touches a contract, data format or migration. Default Sonnet.
   - Model: always Sonnet first (`--dry-run` is free and prints `model: sonnet`, never calls a model). No keyword or risky-file floor picks Opus. ESCALATE to Opus: see "Model ladder" under "Rounds and fix routes".
   - Small route (architect expects <= 20 tasks, the `phase_size` limit, no gate): one stage `.work/F/` (`stage-init`, `task`). Run it: `/run-feature F`.
   - Plan-size checks (`cs-plan check --feature F`): `cs-plan phase --tasks N` stores the estimate in Plan.md. Error for a phase with estimate < 10 and no valid `gate: <reason>`; error for a Plan.md with one phase (use `stage-init`); `combine:` warning (exit stays 0) for adjacent ungated phases whose estimates sum <= 25. `cs-wave run F` logs a `phase-size` metrics event (estimate, actual) after each phase is planned.
   - Big route: `.work/F/Plan.md` with phases (see "Big plans"). Run it: `/run-feature F` (`cs-wave run F`; it runs each phase as a stage). `cs-wave feature --feature F` is an alias for one release.
2. The `cs-*` commands are generated shell wrappers (`tools/cmdindex.py gen-bin`, from `paths.json`): run them as `cs-wave ...`, never `python3 -I cs-wave` (a SyntaxError). To call a tool by script path use `python3 -I <tools>/wave.py`. Run them from the project root (the dir with `pipeline.json`; `/workspace` in the container), or pass `--dir`. `/run-feature <name>` is the one runner: with `Plan.md` it runs the phase driver, otherwise `cs-wave run <name>` (a small stage from step 1, or a resume/re-run after a stop). Output: `Feature|Stage N started.` ... `finished: <msg>` | `needs main session: <msg>` | `error: <msg>`. Stop/resume any time: all state is `.work/<stage>/orch.jsonl` + report files.
3. Costs: `cs-ledger projects --tasks .work/<stage>/TASKS.md`. Its lead figure needs a `subagents/` dir in the session transcript; headless driver sessions are counted only with `--metrics`. `LEAD-COST` lines cover the lead by stage window. Layout: `docs/headless-session-logs.md`.

## Files (all under `.work/<stage>/`)
Layout: top level keeps TASKS.md, orch.jsonl, metrics.jsonl, BLOCKED.md; `reports/` (report-*), `leads/` (leads-*), `audits/` (audit-*, scans.md, tools-check.md, plan-vs-changes.md), `retro/` (retro*, incidents.json). Helper `util.work_path`: readers fall back to the old top-level file.
`orch.jsonl` events (dispatch/report/reject) | `reports/report-<id>.md` agent -> orch | `brief-<name>.md` + `requests/<nn>-<name>.json` anyone -> orch
(`{"agent":"researcher","model":"haiku"|null,"brief":".work/<stage>/brief-<name>.md"}`; consumed requests move to `requests/done/`).
Headless ops role may `rm` under `<project>/.work/` (cleanup step).
`run_summary.py --stage S` (post-exit summary) prints the stage branch tip, the PR state, a `denials: dev=3 reviewer=1` line (hook denials of `tmp/denials.jsonl` per agent kind; label and format in `run_summary.py`, `DENIALS_LABEL` / `DENIALS_ITEM`) and the last three `orch.jsonl` events.
Headless sessions get the Artifact tool only with `CLAUDE_CODE_ARTIFACT=1` and `--allowedTools Artifact`, for the publisher alone (the PUBLISH: line authorizes it; `claude.py`, `ARTIFACT_AGENTS` in `configuration/`).
`cs-plan edit-task --stage S --id N --field F --value V` (fields: title, paths, pattern, test, done, turns, affected; `affected` sets the `Affected tests:` line).
Dev mutation line: when a Done line asks a mutation, or a Predicted path is a test file, the dev brief asks for a `mutation: <what was changed, or none>` line before the report (`briefs.py`, `mutation_note`). The reviewer reruns a mutation FAIL on a clean tree.

## When `/run-feature` stops with `needs main session`
The main session (not `/run-feature`, which only prints) acts as lead: read the named report, fix the cause itself if it can (edit, rerun a command, resolve a merge conflict), then `orch.py retry S --step X --note "what I changed"` (X runs again, note in front of its prompt) or `skip S --step X` (accept as is), and run `/run-feature S` again: it continues from the same place. It asks the owner only for what it cannot decide (data, contracts, money, rights, publishing).

Stage-end order (`pipeline/phases.py`): per merge batch (`merge_wave.py` in worktree mode, `merger` in in-place mode), then `final-test`, `final-webtest` (flag `ui`), `final-docs`, `acceptance` (step `ACCEPTANCE_STEP`; last phase with flag `test`; Plan.md `- cmd:` lines run in a fresh worktree of the stage branch before the merge; FAIL stops the stage).
- Audits, once after all tasks are merged: `audit-run` script (if AUDIT.md has `audit-tools`); `sec-auditor` with `ux-reviewer` (only with `ui` and a ```ux block in AUDIT.md; `ux-shots` script (`ux_run.py`) screenshots first; `<name>` from `UX-VARS: name=value` in TASKS.md); then `arch-auditor`, reading the sec and ux reports. Sec and arch read the stage diff slices (`audit-diff-NN.patch` in the stage audits folder) instead of `git diff`, read the newest findings file by path, and run no test suite, gate or mutation copy (the brief's run boundary). They run no coverage when a project gate measures it.
- Each auditor says CLEAN | FIXES | BLOCKED; fix and re-audit rounds: "Rounds and fix routes". A block never climbs a model ladder by itself: the stage stops, writes `.work/S/BLOCKED.md`, exits 4; the main session decides. Infra failures stop on the first occurrence.
- Flags line in TASKS.md: `flags: ui docs index push merge test audit retro clean audit-low audit-high` (`audit-high` only with a `high-because: <one line>` line, else ignored).
- Audit report files: auditors have no Write tool, so `orch report` copies the report to `audits/<step>.md` (via `util.work_path`) when an audit step ends CLEAN/FIXES and that file is missing. An existing file is never overwritten.

## Trigger log
Every Opus-class or high-effort call (audits, `architect` with `model: opus`, any Opus request, any `effort: high`) is appended to `.work/triggers.jsonl` with stage, step, agent, model/effort and WHY. Its outcome (CLEAN, FIXES, LANDED, MISSING, BLOCKED...) is appended when the report arrives. `orch.py triggers [--stage S]` prints one line each: `important=yes` for FIXES/MISSING/BLOCKED/FAIL, `no` for clean, `?` while pending. Use it at retro to tune the "risky" criteria in `practices/planning.md`.

## Retro
- Slow-suite incidents (`retro/slow-suite.jsonl`, a command that hit its time limit) are listed first in the retro digest, with the tool setting to raise.
- Incidents: `wt.py merge` saves each task's diff to `.work/<stage>/patches/<task>[__<repo>].patch` before the squash and the worktree removal. `orch.py retro` runs `retro/incidents.py scan` (red `final-test`, `merge-fix`, blocked `pr-ready`, matched to the patches by file names in the failure text) and prints one INCIDENT line per trigger.
- The lead reads each INCIDENT, then runs `retro/incidents.py keep --stage S --id I --label reviewer-miss|not-a-miss|unclear --cause ".."`, which writes `<project>/.notes/incidents/<stage>-<id>.md`. `reviewer-miss` also keeps the patch and task spec as a future reviewer-eval case. Project data stays in the project's `.notes`, never in the shared pipeline.
- When `/run-feature` finishes with `retro needed (...)`, the main session runs `orch.py retro --stage S`, adds the transcript numbers from `retro/ledger.py` / `retro/agent_cost.py`, and writes `.work/S/retro/retro.md` (<= 15 lines: tripped signals with numbers, one-line cause each, the pipeline change made in the same pass). A retro is due when any of:

| signal | retro if | source |
|---|---|---|
| high effort | any call at `effort: high` | orch (`triggers.jsonl`) |
| context | lead above 150k tokens; any agent above 100k | ledger / agent_cost |
| turns | dev/reviewer/tester above 40 per call; auditors/architect above 100 (no limit on the lead's turns) | ledger / agent_cost |
| review rounds | any task with 2 failed rounds; Sonnet escalation on more than 25% of tasks | orch |
| useless escalation | a Haiku dev ESCALATE whose Sonnet run is not DONE (ESCALATE, BLOCKED, FAIL); the retro lists the chain per task (`task-5: haiku ESCALATE > sonnet ESCALATE > ...`) and finds why the upgrade did not help | orch |
| audit fixes | any FIXES from sec/arch; fix tasks above 20% of base tasks | orch |
| stuck | 3+ `ask_main` stops, or any retry/skip | orch |
| dispatches | above 30 (limit 40) | orch |
| big reads | 3+ whole-file `Read`s (no offset/limit) above 30k chars in one transcript | retro_numbers |
| explore | 10+ grep/rg calls and fewer than half as many `local.py` calls: point to explore, compare whether `local.py nav\|find` would have been faster/cheaper (code-nav.md) | retro_numbers |
| cost shape | audits+architect above 40% of weighted tokens; any task above 3x the median | ledger |

`orch.py` computes the "orch" rows itself. The "ledger / agent_cost" rows come from a last Haiku step: `ops` runs `tools/retro/retro_numbers.py` (plain script; its failure does not stop the stage; skip with the `no-retro` flag). Tripped names go into the `finished:` message.
`retro/denials.py [--days N] [--projects DIR] [--examples K] [--json]` counts denials of headless (`sdk-cli`) Bash calls: total, rate, per-day rate, and families with count, share and an example. No role split (the transcript has no role).

`retro_numbers.py --out F` writes the report file and prints one line. The file adds per-batch sections (sessions, cost, tool table, per-role calls) from `metrics.jsonl`.
- `LEAD-COST` lines (`retro/lead_cost.py`, script, USD from `pipeline/prices.py`): the lead is the interactive session (entrypoint `cli`) running `cs-wave`/`cs-plan`/`orch.py`. Only its turns inside the stage window (first to last `t` in `orch.jsonl`) count.
- Per stage: the costliest leads and a total, split into cache write / cache read / fresh input / output; wall vs active time; gaps over 5 min and the cost of the cache rewrites after them. `retro-digest` copies them into `retro-digest.md`.
- Per feature: `feature_retro.py` adds "Lead cost of the whole feature" to `feature-problems.md` (all phases, one line each, plus the whole-transcript figure). A second project's lead in the same window counts too.
- `feature_retro.py` counts `ask_main` stops per phase, grouped by cause (first `RETRO_ASK_CAUSE_CHARS` characters, task ids and file paths removed).

**`metrics.jsonl` fields** (`pipeline/metrics.py`). Two line kinds: `session` (one agent call), `total` (one stage). Old-form lines are ignored. Per field:
- `seconds`: claude wall time of the call; includes backgrounded waits, so it can exceed the API time. On `total` lines it is the sum over sessions.
- `seconds_api`: API time only (`duration_api_ms`). Written only when the session carries it; absent in old lines. Compare with `seconds` to see the waits.
- `seconds_wall`: old-form lines only, not written now (the wall clock of a whole batch; parallel sessions overlap, so below the sum of `seconds`).
- `cost_usd`: USD of the call (session), summed on `total` lines. Agent cost only; lead cost is in `LEAD-COST` lines.
- `sid`: claude session id of the call (empty if unknown); the key to its transcript.
- `tools`: per-tool call counts, optional, absent in old lines.
- `denied`: commands the headless agent was denied (`Tool: command`, max 5), optional; a BLOCKED report names its cause here. Each entry ends with the guard name (the `rule` the hook logged in the stage's denials.jsonl, e.g. `Bash: rm -rf x [reason] guard`); absent when no logged row matches.
- `search`: local-search share, optional: calls of `local:find`, `local:nav-def`, `grep`, `glob`; share = local / all.
- `reason`: first line of the report, written only on BLOCKED or FAIL sessions; absent on other verdicts and in old lines.
- `turn_cap`: turn cap the session ran under (`--max-turns`); absent when the run had none.
- `cap_hit`: the session hit its turn cap (turns at or over the cap, or claude result `error_max_turns`); absent otherwise.
- `resumed`: a dev went on in an earlier session (`entry_session`); `sid` then names the shared transcript, and the counts of the line cover this run alone; absent otherwise.
- `ev: probe` lines: one per probed backlog entry (`entry`, `card` written or not, `seams` count, `research`); its cost is the session line `probe-<entry>`.
- `search_calls`: calls of the Grep tool and grep/rg commands in the session; absent when the run has no search count.
- `lp_calls`: local `lp` search calls (`lp find`, `lp nav`) in the session; absent when none.
- `task_type`: task kind from the `Type:` header of the task file; absent when the file or the header is missing.
- `fallback_cost`: USD of the failed vibe attempt, on the claude row that reran it; absent otherwise.
- `escalation_reason`: first line after `ESCALATE` of the report; absent unless the verdict is ESCALATE.
- `LEAD-COST` is always written: one line per lead session, one total per stage or feature. At $0.00 the line ends with `reason: ...` (no window, transcript or session, or tiny or unpriced). The `whole session incl. N subagent log(s)` line adds the subagent logs; compare phases with it.

`metrics.jsonl` session lines carry `tools` (per-tool call counts) from `claude.tool_counts()` (pipeline/claude.py); empty if the transcript is missing.
Context signals (`context` / `context-recall` event lines in metrics.jsonl; thresholds `CTX_*` in `retro_numbers.py`): `context-skipped` (no files named, index failed or nothing matched; reported, never silent), `context-slow` (step over 240 s), `context-recall` (live recall under 60% with 5+ modified files). Live recall = modified pre-existing files that `plan-context.md` listed (`plan_context.py stage`); files matching `context.ignore` are left out. Reference-list eval: `practices/planner-context.md` "Files".
New signals: `wave-cost` (a task above 2x the median task cost of its kind, at least 3 tasks of that kind); `tools-missing` (more than half of sessions without tool data).

## Parallel tasks
Old plans and logs are old-form (read by graph_legacy); `practices/planning.md` "Plan form" says what still reads them.
Shared-path order (`plan_check._overlap_problems`, `plan_files.wave_conflict`): two tasks whose Predicted paths overlap must be ordered by `depends`, except a .jsonl/.tsv/.csv/.ndjson file both list `(rows)`, which may run in parallel. `(mass)`, unannotated and non-line-based files always need a `depends` edge. Edges come from `--depends`.
- `shared:`, `size:` and `neg:` warnings never fail a check. A registry-named or data file listed by 3+ tasks is the `shared-file:` error (`errors_of`).
- `neg:` flags a Done/Test line whose negative grep (`! grep`, `grep -L`, `grep -vq`) searches a bare tag such as `"<script"`: narrow it with an attribute or path, or a later legit fix is blocked.
- `Affected tests:` in a task file is a hint for the dev and reviewer briefs (`briefs.affected_note`).
- `tests-use:` warning (`plan_rules.check_affected_tests`, never fails a check): a code file in Predicted paths whose name is a whole word in code test files that the task neither names nor lists under `Affected tests:`.
- `tests-use:` skips `Type: report`, test-only tasks, names shorter than 4 chars and names more than 10 tests mention; data, docs and styles are not matched.

Cite existence (`plan_check.check_cite_exists`): error `cite-missing:` for a `path:line` cite or backticked file in a task Goal/Done/Pattern line that is neither in the tree nor a Predicted path of the task or of a task it depends on. A cite whose backticked symbol is not near the cited line names the real line.
Plan lint (`plan_lint.py`, constants in `configuration/planning.py`): errors `shared-file:`, `test-env:` (live-Chrome test reads a git-ignored path), `ux-vars:` (ui stage, ux block placeholder, no `UX-VARS:`). `errors_of` drops warning prefixes only; the architect sees them through `plan.py check`.
`next` returns the ready tasks as one `dispatches` list. Starts follow readiness (`graph_ready`): a task starts once its depends are merged and its Predicted paths are free, capped by `max_parallel_tasks`; the merge batch (`b<k>`) is the review and merge unit. `cs-wave --dry-run` writes dispatch events.

## Guardrails (env overrides)
ORCH_MAX_DISPATCH (example value 40; unset: the task-based formula in `pipeline/limits.py` `heavy_limit`: a fixed part from the stage flags plus a per-task share, Sonnet-owned and Haiku-owned tasks weighted differently) | ORCH_MAX_OPUS=3 | ORCH_GATED=publisher (outward-facing agents need the owner via the main session).

## Running the pipeline's own tests (ptest)
`cs-ptest [--jobs N] [--dir D] [PATTERN...]` runs the test files in parallel, prints the slowest files and `N files, F failed, T s`. Exit 0 = every file passes. Patterns select files by name. `--jobs` defaults to the CPU count (max 32), lowered to `PIPELINE_TEST_WORKERS` when that is a positive integer.

## Caveman (terse output)
Only the full skill text saves tokens; a compact paragraph did not. ON for all agents except docs-writer and publisher. The skill is inlined in agent files between `<!-- caveman:begin -->` and `<!-- caveman:end -->` (frontmatter `skills:` does not preload here). Edit `skills/caveman/SKILL.md`, then `python3 tools/sync_caveman.py`. To turn one agent off: delete its block and its `sync_caveman.py` entry.

## Orchestrator behaviours (warnings-1 fixes)
- Usage limit: a session whose result is the limit notice (`You've hit your 5-hour limit · resets 8pm (UTC)`) is not a failed task. `claude.session` waits until the reset plus `LIMIT_MARGIN_S` (`limit_wait` parses the reset; no parsable time: `LIMIT_FALLBACK_S`), sleeps in `LIMIT_RECHECK_S` slices, then reruns without using a retry.
- Total wait per session is capped by `LIMIT_WAIT_MAX_S`; after that the notice is the result. A usage-limit line goes to stderr.
- Retry progress: `orch.py retry` prints one stderr line (`REFRESH_PROGRESS`, `pipeline/cli_orch.py`) before the rebase onto the stage branch; stdout JSON unchanged.
- No grace: `cs-wave` is the only runner (it holds `.work/<stage>/wave.lock`). A dispatch with no report at `next` means its session died: `ask_main` "never reported" at once; the lead runs `retry`. `cs-wave` closes a session `REPORT_GRACE_S` (60 s) after its `VERDICT:` line.
- Unclear verdict: the first missing/unclear VERDICT per task logs an `auto` retry and re-runs the agent; a second maps to the role's safe verdict (BLOCKED/FAIL).
- Pre-approval: `PRE-APPROVED: master merge` in TASKS.md skips the `master-merged` pause; `phases.final_phases` then also skips `branch-cleanup` and `gh pr merge` (`pr-ready` still runs). The lead merges (or squashes locally) and deletes the stage branch by hand, or runs the cleanup command.

## Configuration
- `tools/pipeline/configuration/` is the single home for verdict words, role table (`ROLES`), limits, headless-session flags, environment variable names (`ENV_*`) and their defaults. Add new constants there, never as literals in other modules.
- `branch_work` defaults to `stage/{feature}`; a fixed value in pipeline.json still wins (legacy, no PR steps); `branch_release` defaults to `master`.
- Per-project values (repo folder, audit file name, `branch_work`/`branch_release`, `test_env`, `pr_checks_timeout`) live in `<workspace>/pipeline.json`; `configuration.project(dir)` overlays it on the defaults. No file: defaults and autodetection. Test: `tools/tests/test_configuration.py`.
- `pr_checks_timeout` (seconds, default 1800): how long the PR merge step waits for pending checks before BLOCKED.
- `limit_recheck_s` (tool setting, seconds, default 900; env `CS_LIMIT_RECHECK_S`): a usage-limit wait runs in slices of this length, and the session re-reads the clock after each slice.
- `script_timeout_s` (tool setting, seconds, default 1800; env `CS_SCRIPT_TIMEOUT_S`): kill limit for one no-model script step; env `ORCH_SCRIPT_TIMEOUT` still wins.
- Step limits (tool settings, `tool_settings` in pipeline.json): `max_tries` (4: runs of one role per task), `max_rounds` (2: failed review rounds before the lead is asked), `prereview_free_rounds` and `gate_free_rounds` (2: free rounds back to the dev; `prereview_free_rounds` is at least 1, because its checks stop at that count), `overload_waits_s` ([1800, 3600]: the longest waits for a busy host; [] = no wait). The ask of a used-up limit names the value in force, and the retro lists the asks.
- Driver runs (`wave.py`): test and gate commands are not held to the 540 s agent cap, only to `script_timeout_s` per command (a gate step holds 8 of them); commands agents run keep 540 s.
- Command limits (tool settings): `acceptance_timeout_s`, `long_cmd_timeout_s`, `pr_gate_timeout_s`, `mutation_gate_timeout_s`, `session_timeout_s`, `gate_group_max_workers`; defaults and meaning in `docs/modules/settings.md`. A time-out text names the setting it hit.
- `slow_pass_warn_s` (tool setting, seconds, default 540; env `CS_SLOW_PASS_WARN_S`): a command that passed in a driver run but took longer gets a `slow-pass` row the retro warns about.
- `max_parallel_tasks` (pipeline.json, default 6): the slot count of the slot loop (`run_slots`): how many dispatches run at once; a finished step frees its slot. A task starts only when its depends are merged and its Predicted paths are free.
- `acceptance_timing_flag` (pipeline.json, default none): a flag appended to the project test command in the acceptance lines; timing output goes to the stage reports folder.
- `pipeline_install_check` (pipeline.json, default none): a command run after each phase merge; failure blocks the stage.
- `pipeline_install_sync` (pipeline.json, default none): the command the driver runs when `pipeline_install_check` fails, then the check runs again; `{work_branch}` in it is replaced by the stage branch. Without it the stage blocks as before.
- `changelog_file` (pipeline.json, default `CHANGELOG.md`): the repo-relative changelog. The release steps (changelog entry, GitHub release notes) and the gitattributes lines read it; the PR body lists its added lines as user-visible effects.
- Changed-test gate (no setting): after the Test lines pass, the driver runs every changed or new test file of the job diff that the Test line does not select (`testrun.py`). A Test line with no test-file argument runs none; those files are only noted in the report. When a Test line has words after its test file (`-m browser`, `-q`), the changed files of that runner class are not run: a note names them and the phase gate runs them.
- `cs-plan acceptance --feature F --file P` (command): replaces the Acceptance checklist of the feature plan with the `- cmd:` and `- eyes:` lines of file P. An empty file, or any other line, refuses and leaves the plan unchanged.
- `ci_available` (pipeline.json, default `true`): `false` where no CI runs; `pr-ready` and `master-merged` then skip CI waits and merge on green local gates, and say so.
- No remote (no `origin`, direct flow): `master-merged` runs the `landed` check instead of a lead pause; the check is DONE when the stage is in every local-only release branch (`pr_ops.py`, `_landed_step`).

After any change to the stage sequence (`pipeline/phases.py`, a new script step, agent order): run `cs-wave run S --dir D --dry-run` on a scratch project and read the printed sequence by eye. No test pins the sequence.

## lp-backed script steps
Script steps, task gates, quality run, preflights and the `pipeline.json` keys they read: `practices/pipeline-steps.md`.

## Rounds and fix routes
- Per task, `pipeline/steps.py` `next_step`: Haiku dev -> (opt-in pre-review before every paid review; its FAIL = a dev rework costing one try) -> reviewer.
- On dev ESCALATE, red test run or review FAIL: a retry carrying the failing report (`Rework: fix the findings in <file>`), Haiku first, then Sonnet dev, then the lead. An old `"advice"` key in pipeline.json is ignored.
- Gate failure artifacts: a red task gate keeps its screenshots, page dumps and logs (the `gate_artifact_globs` setting) in a run folder under the stage's `gate-artifacts/` folder. The last line of the red gate report, `gate artifacts: <folder>`, names that folder. The lead finds the failure evidence there; the fixer brief names the same folder.
- A `Type: report` task (see planning.md) has no quality run and no model route of its own. Its pre-review runs in file mode: `prereview.py` judges all Predicted text files in ONE call with `lp judgefiles`.
- Input over `PREREVIEW_INPUT_TOKENS` (40k est. tokens; ceiling 103762 = 128k window minus answer, prompt, 15% safety) = SKIPPED, never chunked. The model lists up to 20 findings; each must quote a shown line or is dropped. Diff mode: ONE `lp review` call, whole diff; stamped `diff-sha` = hash of the files.
- Dev -> test run -> pre-review -> reviewer on Haiku, like any task. The reviewer moves to Sonnet only by E1(c) (its own ESCALATE), where it then stays. `MAX_TRIES = 4` (per task: at most 4 runs of the dev and 4 of the reviewer, any model, then the lead) and `MAX_ROUNDS = 2` are the defaults in `pipeline/configuration/`; a project sets its own (see the step limits above).
- Model ladder (the one home; other docs point here; the rule "Haiku with a gate" is in ORCHESTRATOR.md "Models: Haiku first"): `dev` and `reviewer` start on Haiku. Escalation rules E1-E4 are written once, in ORCHESTRATOR.md "Models: Haiku first" (rules E1-E4 there); the agent files `agents/dev.md` and `agents/reviewer.md` keep their own copies, because agents never read ORCHESTRATOR.md. The driver is `steps.py` `next_step`, tested by `test_escalation_ladder.py`; the wording of the ORCHESTRATOR.md copy is checked by `test_escalation_docs.py`.
  Every Sonnet dev or reviewer dispatch logs its why `E1(a)`, `E1(b)`, `E1(c)` or `E1(d)` (`pipeline/e1.py` `model_for`); a task with no E1 event runs on Haiku. Sticky: after an E1(b) dev dispatch the task's dev stays on Sonnet; after E1(c) the reviewer stays on Sonnet. An Opus dispatch logs its why as `route: <reason>` (auditor rerun, effort-high audit, lead request; `audit_phases.py`, `requests.py`). `pipeline/routing_log.py` checks the log: `unlogged_routes` (a Sonnet or Opus dispatch with neither an E1 letter nor a `route:` prefix) and `off_rule` (an E1(a) dev dispatch before the Haiku tries, an E1(b) dev dispatch before the dev ESCALATE reports, E4).
- The first dev ESCALATE with its reason (E1(b)) goes to the Sonnet dev with the escalate report as rework; the local judge gate reads it first. A second ESCALATE blocks to the lead (E4).
- A dev ESCALATE naming a plan gap goes straight to the Sonnet dev, no judge gate: `ESCALATE: PLAN GAP: <what is missing, file:line>`. From Sonnet it goes to the lead.
- A lead `orch.py retry` prints one stderr line per retried step naming the queued dispatches (`RETRY_QUEUED_LINE`, separator `RETRY_QUEUED_SEP`, `configuration/layout.py`); it also resets the fixer `needs-lead` or `needs-owner` refusal for that ask.
- A FIRST dev run that ESCALATEs with zero edits (no commit, no uncommitted file) also goes straight to Sonnet (`steps.straight_to_sonnet`). A Sonnet failure goes to the lead. `PLAN GAP` matches with `:`, `-`, `–` or `—` and an optional `VERDICT:` prefix (`steps.PLAN_GAP_RE`).
- A lead `orch.py retry` after a dev ESCALATE (last dev report before the marker) starts the dev on Sonnet, why `retry by lead after ESCALATE: Sonnet`. After a reviewer FAIL, a dev BLOCKED or an auto retry it starts on Haiku as before. The plan never marks models.
- `architect` runs Sonnet, Opus only after its `VERDICT: ESCALATE` (contract, data format, schema, migration, save/progress or scheduling change). It writes `.work/F/ESCALATE.md` with why, files and facts found, decisions made and what is open; `cs-plan run` re-runs planning once on Opus, which reads that file first (`plan_run.run`).
- `arch-auditor` and `sec-auditor` start on Sonnet; Opus with `audit-high`, or once after their own `VERDICT: ESCALATE` (first pass only; step `audit-sec-opus`, same report file, turn cap `auditor_escalate_max_turns` 80 vs `auditor_max_turns` 40; both grow with the changed lines (`turn_cap_lines`, `turn_cap_step`, `turn_cap_max`), as do `reviewer_max_turns` 40 and `examiner_max_turns` 80; a hook warns the session at three quarters of its cap; an entry in the `unchecked` list of the status block never passes: a script turns CLEAN or PASS into ESCALATE, or BLOCKED where no stronger model follows; tables `AUDITOR_ESCALATE` / `AUDITOR_START_MODEL` in configuration).
- Auditor effort per call: default `medium`, `low` for a small diff, `high` only per "Risk and audit effort" in `practices/planning.md`.
- Stage checks, `pipeline/phases.py`: `final-test` and `final-webtest` get ONE fix round: FAIL -> `fix_step` (architect adds fix tasks, each with its `Depends:` edges; BLOCKED when the tool or environment failed) -> normal task runs and batch merges -> the check re-runs once (`-2`). A second red result goes to the lead (`ask_main`).
- Each audit that said FIXES gets TWO rounds (`audit_phases`): fix round 1, re-audit `-2` (sec-auditor on Sonnet, Haiku when the fixes are small), then if still FIXES fix round 2 and re-audit `-3`. FIXES from `-3` goes to the lead. Order: tests, browser check, docs, audits, so the audits see the code with the fix tasks.
- A re-run does not repeat earlier checks: after a web-test fix round only the web-test re-runs (each task already ran the gates before its DONE).

## Big plans (Plan.md with phases)
- Each phase is a stage (`.work/<feature>/phases/NN-name/`) with its own TASKS.md, merge batches and docs. `cs-plan stage-init` gives every phase but the last the flags `no-audit no-push no-index no-live no-clean`: middle phases only merge into the work branch (`stage/<feature>`). PR steps are feature-level, not disabled by `no-push`.
- The closing `NN-finish` phase carries the audits (their `master..stage/<feature>` diff covers every phase), `pr-ready`, the master-merge pause, `branch-cleanup`, push, publish, index, live check and cleanup: once for the whole feature. Put `PUBLISH:` / `PRE-APPROVED:` lines only in the last phase.
- Entry: `cs-plan run --feature F --prompt-file .work/F/prompt.md` (the architect's `big` route writes Plan.md), then the phase driver. Start phases by hand (`cs-wave run <feature>/phases/<NN>-<name>`) only to resume one.
- Phase driver: `cs-wave run F [--dry-run]` runs the open phases in dependency order. A phase with no TASKS.md gets one architect session first (so it sees what earlier phases built). Then the stage runs like `cs-wave run`, then `done_when`, then `cs-plan phase-done`.
- The driver stops with exit 4 (back to the lead) on a planning problem, a stage that asks the lead (`NN-finish` ends with the master-merge pause), or a failed `done_when`; exit 3 on a stage limit. Re-running resumes.
- Audits: the last phase always; a middle phase once `audit_every_tasks` (pipeline.json, default 25) tasks piled up since the last audited phase (`pipeline/phase_audit.py`). pipeline.json `sec_audit_paths` (fnmatch list, unset = always): the sec audit runs only when the stage diff touches a matching path.
- pipeline.json keys: `ops_scripts` (list of `cleanup`, `push-master`, `retro-digest`; unset = the ops session) runs those steps by `ops_steps.py`, no model. `preflight_denied` (command prefixes) makes `cs-plan check` flag a Test line that starts with one. `merge_fix_conflict_only` (default off): a merge FAIL without a git conflict goes to the lead, not the merger.
- Install check: after a phase merge, when another phase is open, the driver runs `pipeline_install_check` (pipeline.json; `{work_branch}` = the work branch name; `install_check` in `cli_feature.py`) and blocks on any nonzero exit. The phase stays done: the lead runs `scripts/sync-claude-config.sh --apply`, then relaunches `cs-wave run F`.
- This repo sets `scripts/sync-claude-config.sh --compare {work_branch}`; where that setting is set, the manual `--apply` after each phase is dropped.
- Status line: `cs-wave run` prints one line per batch, e.g. `[p<n>/<m> 02-api] task-3, task-4 · tasks <done>/<total> done · dev×2 · planned 7 Sonnet/Opus calls · $0.40 · feature $1.10 (fixer $0.20, 18%)` (`pipeline/progress.py`). Stage-end steps show their id instead of a batch.
- Headless Bash: `sed -n 'A,Bp' file` is allowed (`SED_PRINT_ALLOW`; cmd_guard `sed_why` denies other `sed -n` forms and scripts, also behind `snip run --`).
- Dev and reviewer sessions get `--add-dir` for `SCRATCH_ADD_DIR` (`/tmp`, roles in `SCRATCH_ADD_AGENTS`), shared by every job with edit rights; the qrun `TMPDIR` of a gate stays private. Only read-only roles also get the project root.
- Plan check `docs`: the `docs` flag with no docs target (a `docs:` line in TASKS.md or PROGRESS.md, or a `## Docs` section in the workspace CLAUDE.md) is an error; `final-docs` would end BLOCKED.
- Stage size: the one task-limit rule. A stage outside a `phases/` folder holds at most `phase_size` (20) tasks that have not started (`phase_size` in `<workspace>/pipeline.json`). A phase holds at most `max_tasks` (30, same file). No other stage cap. Tasks with a dispatch or skip event do not count. `cs-plan check` rejects more; the runner asks the lead if a hand-written TASKS.md exceeds it. Fix tasks from a fix round (`fix-plan` report) come on top. Bigger work: a Plan.md with phases.
- Task output paths: `cs-plan check` (`check_work_paths`) rejects a relative `.work/` path in `Predicted paths:` or `Done:`; use the absolute main-tree path `/workspace/.work/<stage>/...`. A job worktree is deleted afterwards, so a relative output is lost.
- Outputs go to a tracked file or the task report. `check_output_paths` (`plan_outputs.py`) fails a work-folder or git-ignored `Predicted`, `Outputs` or `Done` path of a code task (report tasks excepted); a research task's one `Outputs:` path is tracked (`plan_research.py`). A `.work/` report needs no commit (`wt.commit` skips a clean tree).
- Republish (`PUBLISH:` URLs): a URL with a `publish` entry in `<workspace>/pipeline.json` gets its recipe in the brief (`build` in `cwd`, `{out}` = stage scratch dir). Without one it fails when its page cannot be built.
- Fewer returns to the lead: a failed batch merge (script or `merger`) gets one Sonnet `merger` fix in CONFLICT-RESOLVE MODE (`merge-fix-b<k>`) and a second merge (`merge-b<k>-2`) before the lead is asked. A partial merge of a batch with a stuck task (`merge-b<k>-p<n>`) takes the same route (`merge-fix-b<k>-p<n>`, `merge-b<k>-p<n>-2`; a red gate there still asks the lead). Old-form plans only: a new-form task gets a new batch.
- A failed `index-refresh` or `cleanup` is only a warning. A step running when `cs-wave` stopped is re-run once at the next start, then it is the lead's call. `tools-check` fails only for tools the project's AUDIT.md names (`xtools.py --needed-by`); the ops role may answer FAIL.
- Still the lead's: a task stuck after the Sonnet rounds; a check red after its fix round; the architect's BLOCKED; push, republish or live-check failures; red CI (`pr-ready` BLOCKED); `deps-sweep` notices; the master-merge pause (skip with `PRE-APPROVED: master merge`).
- Sonnet or Opus limit formula (`pipeline/limits.py`, used when `--max-dispatches` is not given): fixed part (2 audits, 1 audit-fix architect, 2 re-audits, 1 test-fix architect; +1 UX audit and +1 web-test fix architect for UI) + 4 per Sonnet-owned task + 2 per Haiku task.
- The formula is recomputed from TASKS.md before every batch, so fix tasks add their share. It is a safety net against runaway loops, not a budget. Tune with `heavy_per_sonnet_task` / `heavy_per_haiku_task` in pipeline.json.
- Limits (`cs-wave`; exit 3 at a limit, a rerun starts the counters again): anchored to the task list. Only heavy sessions (Sonnet and Opus: the dispatch's model, else the agent file's default) count; Haiku sessions and script steps are free.
- Flags: `--max-dispatches` (default: the formula above; also for `orch.py request` and the retro "dispatches" signal at 75%; `ORCH_MAX_DISPATCH` overrides it), `--max-waves` (an alias of `--max-dispatches`; the smaller applies), `--max-sessions` (loop guard, default 60 + 8 per task), `--max-budget-usd` (cost). The status line shows `N Sonnet or Opus calls`.

- Agents and the lead commit through `tools/commit.py --subject "type(area): what" [--body T] [--dir D]` (validates subject, appends the trailer from `commit_trailer` in pipeline.json); nobody writes the trailer or subject check by hand. It never stages.
- Late merges (worktree mode, old-form plans only): when every task of a batch is done, a task whose job branch the batch's merge step never took is merged by a script step `merge-b<k>-late` BEFORE a task that depends on it starts. So no later task branches from a base without a done task's commit. A new-form task gets a new batch instead.
- A task that finishes (or is retried and finishes again) after a late batch gets its own batch, `merge-b<k>-late2`, `-late3`, ...; a batch still running continues under its own ids. Each late dispatch records its tasks (`tasks` in its orch.jsonl event). A task still unmerged after its batch goes to the lead (ask_main). `orch.py retry --step merge-b<k>-late<n>` resets that batch's fix ladder.
- The plan check warns (`prereq:`, never an error) when a task file names another task that it does not depend on. Add the dependency with `cs-plan edit-task --id N --depends M`.
- `edit-task --depends` makes the task (and its dependants) wait for M. It refuses a cycle or a started task that would have to move, prints what changed, and notes when the stage enters dependency mode. The dependency lives in TASKS.md (the graph), not in the task file; the plan check reads only the graph.
- `orch.py retry` prints a `warn` when the task file or note names another task (`task-N`) whose finished work is not merged yet (add it to `Depends:`, or merge it now). `wave.py status` lists the done-but-unmerged tasks.
- Red merge gate and stale branches: `merge_wave.py` merges first, then runs the gates. On a red gate it removes the worktree and branch of every task already on the stage branch; a leftover would make the driver say "unmerged" and block. A fixer repair of a red batch merge is closed by `merge_wave.py --close-batch b<k> --subject "<type>(<area>): <what>" --files <paths>`: it commits only the `--files` paths, runs the gates, and records `merge-b<k>` DONE. It is BLOCKED, and records nothing, when a batch member is not merged, no `merge-b<k>` ladder report exists, the main checkout is off the work branch, uncommitted changes lie outside `--files`, the subject is malformed, or a git commit fails.
- `graph._unmerged_done` treats a done task as settled, and removes its worktree, when its content is on the stage branch (`worktree.settled_job`: `is_merged`, a valid `wt.py mark-merged`, or empty; an empty job with no commit of its own is settled only after a DONE report of its task by a non-script step, so a job never dispatched keeps its worktree). A hand merge needs no `wt.py remove --force`.
- Green results are reused: a task gate or job check that already passed on the identical tree under the same `test_env` is not run again. The key holds the tracked files (ignored ones too), nested repos, the command and the raw `test_env`. Outside state is not in it: the venv, environment variables, linked repos, ignored untracked files, databases; set `gate_reuse` to false when a gate depends on such state. Nothing is recorded or reused while the tree has untracked files, and the job check (no shell) shares no record for a command with shell syntax.
- Gates red on the base (off by default: a red task gate counts against the task; `"gate_base_check": true` turns this on): a red task-gate run (`taskgates.py`) reruns its red commands on the stage base (main checkout at the stage branch). A command red there too is not counted against the task (report: `red on the stage base too`) only when the job run fails no test id the base does not: both runs must name test ids, or neither does (`clear_base_red`, `same_failures`). A job that fails a new test id stays red. Reading runner output this way can pass a new failing test outside Python.
- Matching is by command; a command with test ids is cleared only on those ids (see above). Nothing is cleared when the main checkout is dirty or off the stage branch, for a command the base does not have (an `each` folder the task added), or for exit 124/127 (timeout, cannot run).
- Red on the base at the merge gate: a red merge gate or final test counts against the stage. Such a red base is never recorded or cleared (the preflight refuses to start on it). Only the per-task base check (`gate_base_check`) clears a red. The final test (`run_final`) never turns a base-red gate green: it reports `red on base` and the gate still fails. Its triage (`triage`) sends that failure to the fix plan (`fix-plan-test`, with `FINAL_BASE_RED_RULE`), which fixes it or marks the test as an expected failure with a backlog entry.
- `NO FIX`: a dev that no model can help (e.g. an upstream package with no fixed version) replies `BLOCKED: NO FIX: <why>` (`ESCALATE: NO FIX:` too). The driver asks the owner once and runs no ladder; then `orch.py retry` after the fix, or `skip` (`steps.NO_FIX_RE`).
- `Type: webtest` tasks (steps.py `_next_webtest`): the web-tester agent (Haiku) runs the task. PASS then runs the task's `Test:` lines by script on the stage branch checkout (`testrun.workdir`); DONE ends the task. FAIL/BLOCKED of the web-tester or a red Test goes to the lead once.
- servectl `--directory <folder>` (loopback static server) must lie inside the workspace (symlinks followed); `/` or another project is refused (`serve_rule._outside_workspace`).
- Merging a task branch by hand: `wt.py merge --stage S --task T` or `merge_wave.py --tasks T`. Never `git merge --no-edit job/...`: the commit guard refuses its job-named message and leaves the merge staged.
- `cs-wave` and `orch.py` print `lead context high: Nk tokens, ...` to stderr past 150k tokens (`pipeline/lead_context.py`). Hand off and start the next phase fresh.

## Auto-fixer pause
`cs-wave run` and `cs-wave feature` start the hook in every repo (`pipeline/fixer_launch.py`). When the driver exits blocked with open asks, `pipeline/fixer_hook.py` runs one fixer session (`agent-pipeline/agents/fixer.md`) and relaunches the driver. The fixer writes one fix report per ask in `fixes/` (header: ask id, step, cause, status, proof) and one `backlog.md` line per cause. The lead gets the asks back only on `needs-lead` or `needs-owner`, a failed run, an ask that blocks again, or `max_runs` used up. Off by `--no-fixer` or project key `fixer.enabled` false. Details: `docs/modules/fixer.md`.

## Tools layout
Layout: see `practices/pipeline-dev.md` (Layout). Each moved tool keeps a thin shim at its old path, so agent files, briefs, `lp` and permission allowlists keep working; `tests/test_entry_shims.py` covers the shims.
- Task with no change: `taskgates.py` does not run the gates when every repo of the job worktree is still at its base commit with nothing changed (a read-only audit: its output is outside the repo). The merge gate still runs the real code.
- With `gate_base_check` on, a red gate not cleared against the stage base says why in the report (`not cleared against the stage base: ...`): main checkout dirty or on another branch, command not on the base, exit 124/127, or green on the base (the failure is the task's, or a collision with another task's run).
- Nested repos a task does not list: its job worktree only links them (a write through the link reaches the main repo). When a dev starts, the dev brief snapshots the linked main repos (`pipeline/linkguard.py`, `.wt/<stage>/<task>/linkbase.json`). The first snapshot keeps the tracked and untracked state for the job's life; a later attempt only moves the recorded HEAD up. `wt.py remove` deletes it.
- After the dev, `testrun.py` and `taskgates.py` compare. A tracked file changed since the snapshot is saved as `.work/<stage>/linkwrite-<task>-<stamp>-<repo>.patch` and reverted. New untracked files and a commit in the main copy are only reported, never deleted (another task's test may use them).
- The task goes back to the dev as a red run, not to the lead. What was there at the start (a lead's edit) is not the dev's.
- Tasks running at the same time share the main copy: another task's write after the snapshot is blamed on this one (its patch is kept). A lead's edit between two attempts is blamed the same way. An untracked file is compared by name only. A repo git cannot answer for at the snapshot is not guarded until the next one.
- A dev that must change a linked repo runs `wt.py add-repo --stage S --task T --repo workspace/<course>`. That swaps the link for a real worktree on the job branch and records it, so commit, review and merge cover it. Planned edits still belong in Predicted paths.
- Gate timing: `metrics.jsonl` gets one `gate_cmd` record per gate command, from the task gates (`kind: task`, `task`) or a batch merge (`kind: merge`, `task` = merged ids): `gate`, `rc`, `seconds`, and `base_red: true` when the command was red on the stage base too (`rc` then 0). Read per-gate timings here, not from report text.
- Public-words gate and baseline: see `practices/pipeline-dev.md` (Public-words gate).
