# Working on the pipeline itself

Read this before changing anything under `agent-pipeline/tools/`, `agents/`, `commands/` or `practices/`. Repo-specific; projects use `practices/branches.md`.

## Layout
```
claude-safe/                      git repo (master is the only long-lived branch; see Branch flow)
  pyproject.toml, uv.lock         dev group only; runtime is stdlib
  scripts/dev.sh                  # the one wrapper for all checks; everything lands in ./.uv
  AUDIT.md                        tools and thresholds for auditing this repo
  agent-pipeline/
    tools/                        entry scripts at old paths (plan.py wave.py orch.py local.py qrun.py ...), shared helpers
      audit/ retro/ search/       helper packages (audit_*, scans, qualityrun; feature_retro; local, codesrv, lsp, lpcall, leadparts)
      pipeline/                   core package; configuration/ holds HOME, TOOLS_DIR, AGENTS_DIR, PRACTICES_DIR, tool_cmd()
      localmodel/                 optional local-model (Strata) tools + eval/ + data/
      tests/                      unit and synthetic tests; tests/integration needs a real project
      ptest.py                    THE test entry point: one file per process, in parallel; also the container entry point. Never serial `unittest discover`
    agents/ commands/ practices/ skills/ git/   as before
    parked/MANIFEST.md            the only place parked features live
```

## Rules
- Project agnostic (`docs/ARCHITECTURE.md`): assume no language, layout or toolchain. Commands come from the project's configuration and files; what cannot be run is reported as not checked, never passed silently. A new check is tried on projects of more than one language; a branch per language in code or agent text is a fault.
- Main-dirt guard: `maincheck.py` reports a dev's writes to the main checkout; the `main_guard_ignore_globs` pipeline.json key (default `MAIN_GUARD_IGNORE_GLOBS` in `limits.py`) sets the globs it never reports.
- No literal pipeline home (`~/.claude`) in code: use `pipeline.configuration` (`TOOLS_DIR`, `tool_cmd("x.py")`, ...). Env `PIPELINE_HOME` overrides.
- No project names or `/workspace` in core code or shared docs; per-project values live in the project `pipeline.json` and its own CLAUDE.md / AUDIT.md.
- Values (branches, paths, timeouts, tool lists, flags) come from `pipeline.configuration` as named settings with a `pipeline.json`/env override; a literal in code is a design smell.
- The project file states facts only. A new fact gets a key in `ROWS` of `configuration/project_file.py` and a row in `docs/modules/settings.md`; a value about how the pipeline works is a constant, with no key. Each internal name stands in `ROWS` or in `configuration/removed.py` (`test_project_file.py`). A tool that reads `pipeline.json` itself uses `read_internal`.
- A new setting goes in its area module (the `configuration/` module of its topic, with its `PROJECT_DEFAULTS` entry); the gathering module (`defaults.py`) only merges the area dicts. `verdicts.py` holds only verdict words, verdict word tables, role names and the role table.
- Local-model-only code goes in `tools/localmodel/`; core must work with Strata down.
- Parked = `parked/<name>/` + a MANIFEST entry; dead experiments are deleted (history and tags are the archive).
- Open pipeline work is filed with `cs-backlog add` (how: `practices/backlog-entry.md`), then listed with `cs-backlog list`; a parked feature gets a backlog entry, not a line in a practice file.
- Every test runs by default: there is no opt-in timing skip. Plan check refuses a `Test:` line that names a test file with `timing_sensitive` or `TIMING_TESTS` guards (`timing-guard:`).
- A test file that imports `pipeline` or `tests` puts the tools dir on `sys.path` above that import (`sys.path.insert(0, ...)` as in `test_gate_source_guards.py`). A single test file run alone, without the pyproject pythonpath, otherwise fails with ModuleNotFoundError. The guard `test_tests_syspath_guard.py` (`EXEMPT_UNTIL_FIXED`) fails a file that breaks this rule.
- A test with no assertion needs the `# noassert:` marker and a reason on its def line or the line above; `pipeline/empty_tests.py` (testrun gate) reports the others.
- Merge-only tests: files in `merge_only_tests` (pipeline.json) run only in the merge gate; a bare `dev.sh test` skips them, a PATTERN that names one selects it.
- Scan tools (vulture, knip) are not in the dev sandbox allowlist and stay out of it: a task whose Goal, Test or Done runs one fails plan check (`scan-tool:`). The lead or scout runs the tool and writes the hit list into the task file.
- Tests clean up after themselves (temp dirs, files, sockets, processes, worktrees, env): see `.claude/CLAUDE.md`; `ptest.py` and `tests/conftest.py` set a scratch `TMPDIR` per run as a safety net.

## How to add a step / an agent
Step (a driver step in `pipeline/phases.py` or `audit_phases.py`):
1. Add its id as a named constant in `pipeline/configuration/`.
2. Add the phase function (yields `step(...)` lists), call it from the stage graph; respect `pipeline/graph.py` flags.
3. Add its verdict words to `ROLES` in `configuration/verdicts.py` if it reads a report.
4. Add a line to the step list in `practices/orch-pipeline.md` (stage-end order).
5. Test: a graph/phase test in `tests/` plus a verdict-parsing test; then `dev.sh check`, `ccn`, `test`.

Agent (a file in `agents/`):
1. Create `agents/<name>.md` with frontmatter `name:` (= file name), `description:` (one line), `model:` (`haiku`, `sonnet` or `opus`).
2. Auditors and model tables also go in `configuration/` (`AUDITORS`, `AUDITOR_START_MODEL`, `ROLES`) plus the turn cap if needed.
3. Add it to `practices/orch-pipeline.md` (model ladder) when it changes the model route.
4. `test_agent_frontmatter.py`, `test_agent_model_tables.py` must pass.

## Daily commands (host or container, from the repo root)
| command | does |
|---|---|
| `scripts/dev.sh sync` | create the repo-local venv from `uv.lock` (all of it stays in `./.uv`) |
| `scripts/dev.sh lockcheck` | exit 1 when the venv differs from `uv.lock` (run `sync` to fix); exit 2 when uv fails |
| `scripts/dev.sh check` | every check of CI's `checks` job, from the one list `check_steps` in `scripts/dev.sh`; runs every step and names each red one. Must be clean. A new check goes into that list, never into the workflow |
| `scripts/dev.sh fix` | ruff format + safe autofixes (F401 manual: some unused imports are re-exports) |
| `scripts/dev.sh test [PATTERN...]` | unit and synthetic tests via `ptest.py` (parallel); `dev.sh pytest` = serial for `-k`; container-only tests skip with "container only: X not installed" |
| `scripts/dev.sh itest` | integration tests on this repo's settings, or on the project in `PIPELINE_PROJECT_DIR`; the project is read, never modified; a step of `check` |
| `scripts/dev.sh cov` | tests with branch coverage; fails below `fail_under` (90) |
| `scripts/dev.sh dead` / `sec` | steps of `check`: vulture / bandit (reviewed skips and `# nosec Bxxx  # reason` markers) |
| `scripts/dev.sh gate` | `check`, then `dev.sh test` |
| `scripts/dev.sh clean` | delete `./.uv` and all caches: the host is clean again |

Cache: every dev.sh tool lives in `./.uv` (or `DEV_UV_DIR`; worktrees share one venv: `sync` prints a shared-venv notice and syncs through the link).

`UV_BIN` names an absolute uv binary for a run under a CI-like PATH (pr-ready and final gates). The `uv` wrapper in `scripts/dev.sh` calls it when set and falls back to `uv` on PATH otherwise.

The CI-like PATH (`ci_gate_path`) is the project venv bin, then the system dirs of the setting `CI_PATH` (env `CS_CI_PATH`). The CI-like PATH prefixes the project venv bin. The old `ci_like_path` key in `pipeline.json` is ignored with a warning (test `test_legacy_ci_like_path_key_is_ignored_with_a_warning`). The old env `CS_CI_LIKE_PATH` is still read as a fallback, with a warning that names `CS_CI_PATH`.

Gate timing: each gate run is timed against `gate_time_warn_s` in pipeline.json (`unit` 120, `merge` 300, `full` 540 s); an overrun warns in the metrics, never changes the exit code. `dev_gate_audit` warns on full-gate runs, repeats, slow Bash calls; the DONE verdict stands. Gate growth: `gate_time_growth` in pipeline.json (`{"baseline_s": {gate name: seconds}, "max_pct": 25}`) turns a final-gate command red when its run grows over its baseline by more than `max_pct` percent; the report names the gate and the growth. Default: no baseline, so off. Final gate only, not the merge or task gates. Set each baseline from a green run with the same `gate_slots`; raise it by hand when the growth is intended.

In the container the full suite also runs as `cs-ptest`; after a stage-sequence change add a case to `tests/test_stage_sequence.py`.

## Commands and paths
- `agent-pipeline/paths.json` is the single place to remap on a move: the `cs-*` command names and their scripts.
- Container commands are `cs-<key>` (`lp` keeps its name); wrappers in `agent-pipeline/bin/`; regenerate with `cmdindex.py gen-bin`.
- Hooks in `settings.json` run `cs-cmd-guard`, `cs-review-guard`, `cs-model-guard` (`command -v X && exec X || exit 2`: missing wrapper blocks); a wrapper whose `paths.json` entry has `"guard": true` turns every guard failure (syntax error, crash, signal) into exit 2, the only code Claude Code blocks on; the image needs `~/.claude/bin` on PATH.
- Agent files and practices are the same on the host and in the container: name an installed file `~/.claude/<path>` (Read, Grep and Glob expand `~`), a command `cs-<key>`, and the project folder "project root". `test_no_literal_paths.py` checks it.
- Host-only commands (`run`, `dev`, `release`, `image-build`) keep their `scripts/*.sh` form.

## Release and agents (claude-safe repo only)
- `scripts/pr-gate.sh` (`cs-pr-gate`) is the pre-PR gate on the branch: ruff, mypy, tests with coverage floor, vulture, bandit, container suite (`GATE_IMAGE`, default `claude-safe:rust`), gitleaks. It never merges or pushes; CI runs host checks and gitleaks only.
- Container run, no setup: `docker run --rm --network none -v "$PWD":/src:ro -w /src --entrypoint python3 claude-safe:rust -I /src/agent-pipeline/tools/ptest.py`.

## Branch flow of the claude-safe repo
Same flow as every repo (`practices/branches.md`). The main checkout stays on `master`; never switch it while a stage runs. Work in a worktree: `git worktree add ../claude-safe-<topic> -b <topic> origin/master`; one commit per meaning. Before the PR: `scripts/pr-gate.sh` clean. Then `git push -u origin <topic>`, `gh pr create`, wait for `ci`, `gh pr merge N --squash --delete-branch` (tags/releases: owner's word). Afterwards `git pull --ff-only` in the main checkout and `git worktree remove` the topic worktree.

## Who edits the pipeline code (claude-safe sessions)
The lead plans, decides, reviews and merges; it does not write pipeline code when a gate can judge the change.
- **Code change with a test**: dispatch the `dev` agent with a brief (Haiku first, Sonnet after an ESCALATE or failure, `agents/dev.md`); one agent per change, own worktree, never two on the same files.
- **Lead does itself**: docs and backlog text, one-line config values, a merge, a decision. Read code with `lp nav` / `lp find` or the `scout` agent, not grep.
- After the agent returns: `git diff --stat`, then `dev.sh check` and `dev.sh test`; red goes back to the same agent, not a hand fix.

Brief template (paste into the prompt, fill every line):
```
Task: <one sentence: the behaviour that must change, with evidence (event, file:line, log line)>
Where: <files/functions the planner expects; a prediction, not a limit>
Rules: read agent-pipeline/practices/pipeline-dev.md; no literals in code; stdlib only at runtime
Test: a test in agent-pipeline/tools/tests/ that fails before and passes after; tests clean up temp files and processes
Done when: `scripts/dev.sh check` clean and `scripts/dev.sh test` green; reply with changed files, test names, anything not done
Out of scope: <not to touch>
```

## Public-words gate (`public_forbidden_words`)
- Setting: the `public_forbidden_words` list in the project `pipeline.json` (key `PUBLIC_FORBIDDEN_WORDS_KEY` in `configuration/public.py`); default: no words. Env var `PIPELINE_PUBLIC_FORBIDDEN_WORDS` (comma-separated) overrides it. Private words go in that env var, never in `pipeline.json`: the file is tracked and public.
- Scan: every tracked text file (NUL in the first `PUBLIC_BINARY_SNIFF_BYTES` skips it), line by line, case-insensitive, plain text; blank words ignored. Code: `pipeline/public_words.py`.
- Docs skip: an empty words list or a non-public repo returns clean without scanning; a private repo never fails on its docs.
- Gate: `ops_steps.py public-words --dir D` prints `file:line: word` per hit, exits non-zero on any; the dev runs it before DONE, fixes every line.
- Baseline: `public_words_baseline` in pipeline.json (default `docs/public-words-baseline.txt`); key = `file TAB word TAB stripped line text` (no line number). `public_words.read_baseline`/`diff` compare; blank and `#` lines ignored, missing file = empty. Generator: `public_words_baseline.py` (`--write`, `--dry-run`, `--check` or `--words`).
- On a public repo a hit not in the baseline fails the gate (`file:line: word` + `add to <baseline>: <key>`); a baseline entry with no hit prints `stale: <key>`, no fail.

## CI reads (pr-ready)
- CI status comes from `gh run list --commit <head sha>` (`pipeline/pr_ops.py` `_ci_runs`), never `gh pr checks`: a token without the checks scope cannot read it.
- `&&` lint: a CI line `a && b` counts as known when each part is a gate command; the same split feeds `ci_drift`, so a chained lint line is not drift.

## Rework path note
- A rework or retry note names the file, the line and the replacement text (task-12 rule; `cli_orch.py`, `ORCHESTRATOR.md`).
- A rework note that asks for a cite ends with "cite the full repo-relative path, not a bare file name" when the cite has no directory.

## Mechanical changes
Moves, renames, rewrites: a script with a dry run first, `--apply` to execute; tests decide.

## Lesson: agent cwd must be the tree it edits
- Cause: a dev with cwd = main wrote into main; MAIN-DIRT blamed the job.
- Rule: a dev agent's cwd is its job worktree; reviewer and read-only roles keep the project cwd (`--add-dir` for other trees). `write_guard` (`tools/write_guard.py`) denies main-checkout writes from a dev session.

## Lesson: red base gates and nested course repos
- Cause: a dev edited through a nested repo link (`workspace/<course>`); parallel gates collided on one fixed test file.
- Rule: a link is not read-only. `linkguard.py` snapshots it at dev start, reverts tracked changes after, keeps the patch. A dev that must change that repo runs `wt.py add-repo`. A red gate counts against the task, also when it is red on the base: a dev that cannot fix it inside the task skips a test its change does not touch the project's way, with a backlog entry, or reports BLOCKED with the gate and the test.
- Rule: an event with a `task` key carries what the retry ladder reads (`role`); a log-only event uses another key. Wait/sleep functions take an injected clock and sleep, so a test never sleeps for real; messages and file names live in `pipeline.configuration` (`LINK_*`, `BASE_WHY_*`, `CLEAR_WHY_*`). See `agents/dev.md`, `ORCHESTRATOR.md`.

## Lesson: a missing hook binary on Edit or Write must fail open
- Cause: a fail-closed write hook blocked every dev write in job worktrees (2026-11-24); its binary was not on PATH.
- Rule: a write guard on Edit or Write exits 0 when its binary is missing (fail open); Bash/Agent hooks and the review guard stay fail closed by decision. This covers a missing binary only: a write guard that is installed but crashes denies the write (wrapper, exit 2).
- Proof: `test_hook_commands.py` runs each fail-open hook with an empty PATH, asserts exit 0; `unguarded_names` flags unguarded cs- hooks.

## Lesson: UI jobs need a grounded process
- Cause: screens drawn without a glossary or inventory: dead links, invented terms.
- Rule: a UI job starts from a glossary (owner-approved terms), journeys and an inventory (every screen and link); owner signs off the glossary, then again before the prototype.
- Proof: `ui_inventory_check.py` flags dead links and glossary-missing terms.

## Standing lessons
- `wt.py remove` refuses a branch whose hand-made commit was squashed (`differs in X`): run `wt.py mark-merged` first. Hand merges use `wt.py merge` / `merge_wave.py`.
- A task that writes `.git/info/exclude` cannot be a dev job in a job worktree: plan it as a lead/script step.
- Tests must pass `dir=` to the code under test so a project `pipeline.json` in the cwd cannot leak in.
- Soft scope: failures caused by the dev's own change in any file are the dev's to fix and are reported under `Extra files:`. Watch the conflict rate per merge batch; many conflicts mean the task split is wrong.
- Lead does the merge to `master` (stage-branch squash, PR squash-merge without asking); the `vX.Y.Z` tag needs no confirm. Push is possible via `gh`.
- Never wait with `until [ -z "$(pgrep -f X)" ]`: pgrep -f matches the waiting shell. Wait on a file or ls-remote result with an until-loop that sleeps between checks (`until <test>; do sleep <seconds>; done`), or end the turn and take the backgrounded command's own notification.
- Retro carry-over: architect verifies every CLI, path and count in a plan with a scout; bulk-data briefs state a text pre-filter, never "all rows"; watcher scripts never pgrep/pkill the driver; the lead delegates debugging to dev/ops/scout; briefs name the interpreter/env and whether `-I` is allowed.
- `orch.py retry` needs a driver relaunch; stop the old driver run first, or stale BLOCKED lines read as current.
- Node unit tests through `qrun.py` use the `unittest discover` form; scoped eslint uses the Test form. The audit mirror (`audit_run._mirror`) can hide worktree changes if its symlinks point at the wrong repo. jscpd lives in `/opt/jstools/node_modules/.bin`, `npx --no-install` cannot see it: use `audit_run.py <repo> --only jscpd`.
- The merger in conflict mode resolves by taking the dev side: review those merges.
- Artifact tool republish rules: read the page, then read each changed published file with `path`, in an earlier turn than the publish. After an "identical content" refusal on a deliberate replacement, publish again unchanged. The claude-artifacts MCP stays disconnected after `/login` (HTTP 404).
- A hand-dispatched dev leaves work uncommitted in the main checkout; the dirty preflight catches it at the next pipeline start.

## Guard decision record
- The guards (`review_guard.py`, `cmd_guard.py`) allow-list was widened on purpose to cut denials, so add no new denials without measured harm (the one owner-approved exception: a read-only agent may write only its own report, `report_guard.py`); if a reviewer or dev is seen damaging files outside its worktree, prefer a read-only mount over more deny rules.
- Measured harm so far: a reviewer mutated a file in the job worktree and ran the test in the main checkout, so the mutation "survived" and the review failed with no finding. `review_guard` therefore refuses a qrun call that starts outside the job worktree of a reviewer session.
