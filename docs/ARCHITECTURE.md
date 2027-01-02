# Architecture

## Map
claude-safe runs Claude Code in a throwaway Docker container. Only the folder you mount is reachable from the host ([README.md](../README.md)).
- `Dockerfile` - the base image.
- `run.sh` - host launcher: builds the profile chain on the base image and starts the container.
- `profiles/` - optional toolchain layers (`*.Dockerfile`) stacked on the base image.
- `scripts/` - host-side dev checks, pre-PR gate, config install and sync, agent rendering.
- `agent-pipeline/` - agents, tools and practices of the pipeline.
- `docs/` - this map, and per-module contracts in `modules/`.

## Design rule: project agnostic
- The pipeline works on any project. No step, check, brief or agent text assumes a language, a folder layout or a toolchain.
- Commands come from the project's configuration (`pipeline.json`) and its files, never from the pipeline's code.
- What cannot be run is reported as not checked and shown to the lead. It never passes silently.

## Modules
- [scripts](modules/scripts.md) - host-side dev checks, pre-PR gate, config install and sync, agent rendering.
- [profiles](modules/profiles.md) - optional toolchain layers (`profiles/*.Dockerfile`) stacked on the base image.
- [backlog](modules/backlog.md) - the backlog file and its entry format, the cs-backlog tool (add, run ID..., queue-feature), the agent permissions on it, the unattended backlog.md loop with its state and lock, the driver refusal, wake order, giving up, notification, timer, the queue of one roadmap per project with features and held features, and the setup how-to; the run notices of the driver and the planner are in [scripts](modules/scripts.md).
- [pipeline](modules/pipeline.md) - the pipeline's module map: the split tool modules and what each part of a planned stage does.
- [settings](modules/settings.md) - the project file `pipeline.json` for a project owner: its keys, which command runs when, how to check and rewrite a file.
- [internal settings](modules/settings-internal.md) - the setting names the code reads, their override order (defaults, `pipeline.json`, `pipeline.local.json`, `PIPELINE_OVERRIDES`) and defaults, and the per-PC local files in `~/.config/claude-safe/`.
- [flow](modules/flow.md) - one planned stage in order: plan, dependency graph, checks, review, merge batches, with each rule at its step.
- [planning](modules/planning.md) - how a plan is made: the planner models, what `cs-plan` answers and fills in, and the shape limits that only advise.
- [shell-parser](modules/shell-parser.md) - the one shell parser (`pipeline/shellwords.py`, quote-aware `split_commands`) and the six command splitters, used by the cmd_guard, review_guard and safeshell guards.
- [gates](modules/gates.md) - when a check need not run: a pass on the same files, or another check that contains it; what the record cannot see.
- [pr-gates](modules/pr-gates.md) - pipeline merge gate: check runs read fail closed, PR alerts as new findings, the bounded fix round, the merge re-check of the exact head.
- [examiner](modules/examiner.md) - the examiner of backlog entries: packs, sessions that hold several entries, triage in shadow, proof scripts, the second look, fix tasks by script, an entry that is not met.
- [providers](modules/providers.md) - provider routing per role: the route table, the usage-limit and clean-failure fallback, the vibe confinement.
- [rework](modules/rework.md) - what follows a red check or a failed session: dev ladder, rework brief, second-provider handover.
- [vibe-sign-in](modules/vibe-sign-in.md) - the credential of a Mistral Vibe session: the API key, or a short-lived token of the browser sign-in; the sign-in folders hidden from Test lines and gates
- [provider-pause](modules/provider-pause.md) - the second provider at its usage limit: skipped until the reset
- [fixer](modules/fixer.md) - auto-fixer pause hook: one fixer session clears a driver block that is a fault of the pipeline, or tries project code as the last resort, then the driver relaunches; the table of block causes and who handles each; fix reports, backlog.md line, metrics.
- [haiku.py](../agent-pipeline/tools/haiku.py) - Haiku fallback of the local-model call sites: a pipeline-side module (it imports `pipeline.*`); `search/local.py` lazy-imports its `haiku_fn` for the default fallback.
- [report marks](../agent-pipeline/tools/pipeline/report_marks.py) - the facts a report carries (counts, PLAN-ERROR, NO FIX, gate veto), read from its text or its status block and kept on the report event; `marks` is the one reader.
- [report write](../agent-pipeline/tools/pipeline/report_write.py) - `cs-report write`: every agent role hands over its report as JSON fields plus text in an input file (`<report>.in`, written with the file tool: Claude Code refuses a heredoc with braces, quotes or backslashes in some places), also the read-only ones, the architect of `cs-plan run` and the reviewer of the manual acceptance items; the tool asks the driver's own readers and refuses what they would drop or read otherwise. A dev's DONE that lacks a line the task's Done criteria ask for is refused too, with the driver's own check ([report_preflight.py](../agent-pipeline/tools/pipeline/report_preflight.py)). The same check asks for the test of each Done claim ([claim_map.py](../agent-pipeline/tools/pipeline/claim_map.py)) and for the removed names that other tracked files still use ([fallout.py](../agent-pipeline/tools/pipeline/fallout.py)). A DONE also needs the handoff note its brief asked for ([handoff.py](../agent-pipeline/tools/pipeline/handoff.py)). It writes only the session's own report file. When a session leaves none, the driver takes its last message as the report. Each attempt of a session starts without the input file an earlier one left ([report_input.py](../agent-pipeline/tools/pipeline/report_input.py)).
- [file_commands](../agent-pipeline/tools/pipeline/file_commands.py) - the project's test commands: which command of `test_files` runs which test file, and the report line of the files that did not run.
- [changed_select](../agent-pipeline/tools/pipeline/changed_select.py) - test-line and changed-test selection for testrun: split a Test line into argv, find the test files a job diff changed, read a red command's verdict.
- [fixer_retry](../agent-pipeline/tools/pipeline/fixer_retry.py) - the retry writer of the fixer hook: runs `orch retry` for the step of a fixed ask when the fixer session did not write it.
- [early_plan_trigger](../agent-pipeline/tools/pipeline/early_plan_trigger.py) - closing hook of a run: starts the early plan of the next phase when the `early_plan` setting is on and its checks pass.
- [early_plan_child](../agent-pipeline/tools/pipeline/early_plan_child.py) - the `plan-early` child: plans one phase from the code at its commit and sets the early plan record.
- [early_plan_recheck](../agent-pipeline/tools/pipeline/early_plan_recheck.py) - recheck of an early plan record at phase start: keeps, replans or discards the plan.
- [early_plan_state](../agent-pipeline/tools/pipeline/early_plan_state.py) - the early plan record file in a stage folder: its status, commit and Plan.md row digest.
- [early_plan_tree](../agent-pipeline/tools/pipeline/early_plan_tree.py) - the code tree at a fixed commit that an early planner reads: a detached git worktree, removed on exit.
- [tests](modules/tests.md) - unit tests of the pipeline tools in `agent-pipeline/tools/tests/`, run through ptest.py with per-test scratch TMPDIR and a suite hygiene guard.

## Flow
1. [Dockerfile](../Dockerfile) builds the base image.
2. [run.sh](../run.sh) builds the profile chain, each layer on the image before it, and starts the container. Each result is cached under the profile names.
3. Inside the container, [entrypoint.sh](../entrypoint.sh) is the entry point.
4. On the host, `scripts/dev.sh` runs lint, format, mypy and the test suite through [ptest.py](../agent-pipeline/tools/ptest.py). [image_test.sh](../scripts/image_test.sh) runs the same suite in the image. [pr-gate.sh](../scripts/pr-gate.sh) runs both plus gitleaks as the pre-PR gate.
5. [sync-claude-config.sh](../scripts/sync-claude-config.sh) copies `agent-pipeline/` into `~/.claude` through [install-claude-config.sh](../scripts/install-claude-config.sh). It is a dry run unless `--apply` is given. `--compare` writes nothing and is the check the driver runs after a phase merge.

## Entry points
- `run.sh` - start a session. `--here` mounts the current folder; `--rebuild` rebuilds the base and the profiles.
- `scripts/dev.sh` - the dev subcommands are listed in [scripts](modules/scripts.md).
- `scripts/pr-gate.sh` (`cs-pr-gate`) - the pre-PR gate. It never merges or pushes.
- [pipeline_auto.py](../scripts/pipeline_auto.py) - starts a planned stage or feature in auto permission mode (opt-in).
- [entry.py](../agent-pipeline/tools/pipeline/entry.py) - shared entry helpers for the pipeline entry points: the status-line formatter, the shared run flags, the open-phase resolver and the feature-level BLOCKED copy.

## Build and test commands
- Build images: `./run.sh --rebuild`.
- Checks: `scripts/dev.sh check` runs every step of `check_steps` in `scripts/dev.sh`, the one list that CI and the pipeline gates run too: lint, format, types, docs, shell and Dockerfile lint, tree guards, dead code, security, complexity, baselines, integration tests (the steps are in [scripts.md](modules/scripts.md)); `scripts/dev.sh test` (parallel tests); `scripts/dev.sh cov` (coverage); `scripts/dev.sh ccn` (complexity limit 15 over the Python, JavaScript and Go of `agent-pipeline/tools`); `scripts/dev.sh links` (relative links and anchors in the docs); `scripts/dev.sh stale` (names in doc code formatting must exist).
- CI (the `ci` workflow) runs `scripts/dev.sh check` and the cov run. Fetched binaries (hadolint, gitleaks) are checked against a pinned sha256 before they run.
- Container suite: `scripts/image_test.sh [IMAGE]`.
- Pre-PR gate: `scripts/pr-gate.sh`.
- Setup: `scripts/dev.sh sync` needs `uv` and a system Python 3.11+.
- Tests of the pipeline live in `agent-pipeline/tools/tests/` - see [tests](modules/tests.md).
- Test runner guard: [ptest.py](../agent-pipeline/tools/ptest.py) (`unmatched_patterns`) fails the run when a test pattern matches no file, so a missing named test file cannot pass silently. A run from a job worktree imports that worktree's own pipeline code. A test of a broken module makes the run red.

## Shared state
- Tool caches and the venv live in `./.uv` of the checkout, or in the folder named by `DEV_UV_DIR`.
- Pipeline stage state is runtime data in an ignored work folder, not in the repo.
- The browser profile `browser-profile/` lives on the host and is mounted into the container.

## Docs
- Purpose, invariants and contracts stay in these docs. Per-module contracts are in `docs/modules/<slug>.md`.
- File and symbol locations come from `lp nav` (`outline`, `symbols`, `def`, `refs`). This file and the per-module contracts name symbols, not `path:line`.
- What a change did belongs to the commit, the PR and the retro, not to these docs.
