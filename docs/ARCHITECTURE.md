# Architecture

## What it is
claude-safe runs Claude Code in a throwaway Docker container. Only the folder you mount is reachable from the host ([README.md](../README.md)).
The repo builds the base image and optional toolchain layers, provides host-side dev and release scripts, and carries the pipeline under `agent-pipeline/` (agents, tools, practices). The decisions of past stages are in [decisions.md](decisions.md).

## Modules
- [scripts](modules/scripts.md) - host-side dev checks, pre-PR gate, config install and sync, agent rendering.
- [profiles](modules/profiles.md) - optional toolchain layers (`profiles/*.Dockerfile`) stacked on the base image.
- [pr-gates](modules/pr-gates.md) - pipeline merge gate: check runs read fail closed, PR alerts as new findings, the bounded fix round, the merge re-check of the exact head.
- [providers](modules/providers.md) - provider routing per role: the route table, the usage-limit and clean-failure fallback, the vibe confinement.
- [fixer](modules/fixer.md) - auto-fixer pause hook: one fixer session clears a driver block with open asks, then the driver relaunches; fix reports, later.md line, metrics.
- [haiku.py](../agent-pipeline/tools/haiku.py) - Haiku fallback of the local-model call sites: a pipeline-side module (it imports `pipeline.*`); `search/local.py` lazy-imports its `haiku_fn` for the default fallback.
- [tests](modules/tests.md) - unit tests of the pipeline tools in `agent-pipeline/tools/tests/`, run through ptest.py with per-test scratch TMPDIR and a suite hygiene guard.

## Split tool modules
Each module below was split out of a larger one under `agent-pipeline/tools/`. The module it came from re-exports its names where its callers need them.
- [cmd_guard_rules.py](../agent-pipeline/tools/cmd_guard_rules.py) - sed and servectl rules of cmd_guard.
- [review_guard_rules.py](../agent-pipeline/tools/review_guard_rules.py) - path, git and redirect rules of review_guard.
- [qrun_parts.py](../agent-pipeline/tools/qrun_parts.py) - summary and excerpt parsers of a finished test command's output.
- [agent_files_rules.py](../agent-pipeline/tools/localmodel/agent_files_rules.py) - read-only tool implementations of the explorer model.
- [localdev_pack.py](../agent-pipeline/tools/localmodel/localdev_pack.py) - local developer context pack for a planner or auditor.
- [localdev_prompt.py](../agent-pipeline/tools/localmodel/localdev_prompt.py) - local developer policy file, task-header parsing, command allow-list and system prompt.
- [plan_context_parts.py](../agent-pipeline/tools/localmodel/plan_context_parts.py) - files the local model names per plan request section, and their cache.
- [audit_web_phases.py](../agent-pipeline/tools/pipeline/audit_web_phases.py) - web and UI audit steps and the UX block check.
- [briefs_leads.py](../agent-pipeline/tools/pipeline/briefs_leads.py) - code, doc and test slices of the dev, fix and reviewer briefs.
- [briefs_notes.py](../agent-pipeline/tools/pipeline/briefs_notes.py) - note lines the dev, fix and reviewer briefs carry.
- [claude_proc.py](../agent-pipeline/tools/pipeline/claude_proc.py) - tracking of the headless `claude` processes and the signal guard.
- [cli_orch_cmds.py](../agent-pipeline/tools/pipeline/cli_orch_cmds.py) - green-check of `orch.py retry` before any reset.
- [cli_plan_batch.py](../agent-pipeline/tools/pipeline/cli_plan_batch.py) - `plan.py batch` and the `edit-task` dependency helpers.
- [cli_wave_ask.py](../agent-pipeline/tools/pipeline/cli_wave_ask.py) - BLOCKED ask text of the wave driver.
- [cli_wave_dry.py](../agent-pipeline/tools/pipeline/cli_wave_dry.py) - `--dry-run` of the wave driver in a scratch copy.
- [cli_wave_lock.py](../agent-pipeline/tools/pipeline/cli_wave_lock.py) - lock files of the wave driver.
- [cli_wave_status.py](../agent-pipeline/tools/pipeline/cli_wave_status.py) - status, metrics and follow views of the wave driver.
- [phases_publish.py](../agent-pipeline/tools/pipeline/phases_publish.py) - publish steps after the release merge.
- [phases_test.py](../agent-pipeline/tools/pipeline/phases_test.py) - final test, serve stop and web-test batches.
- [plan_check_feature.py](../agent-pipeline/tools/pipeline/plan_check_feature.py) - feature folder checks of `plan.py check`.
- [plan_check_notes.py](../agent-pipeline/tools/pipeline/plan_check_notes.py) - carried-over and later notes checks, and stage limits.
- [plan_check_publish.py](../agent-pipeline/tools/pipeline/plan_check_publish.py) - PUBLISH, UX and UI registry checks.
- [plan_check_stage.py](../agent-pipeline/tools/pipeline/plan_check_stage.py) - one stage's TASKS.md checks.
- [plan_check_task_rules.py](../agent-pipeline/tools/pipeline/plan_check_task_rules.py) - affected-pin warnings of a task.
- [plan_phases.py](../agent-pipeline/tools/pipeline/plan_phases.py) - Plan.md phase rows and phase folders.
- [plan_rules_done.py](../agent-pipeline/tools/pipeline/plan_rules_done.py) - done-when, acceptance and release-flag rules.
- [plan_rules_gates.py](../agent-pipeline/tools/pipeline/plan_rules_gates.py) - gate and path rules of plan_rules.
- [pr_checks.py](../agent-pipeline/tools/pipeline/pr_checks.py) - CI, check-run and PR-alert gates before a stage PR merges.
- [pr_land.py](../agent-pipeline/tools/pipeline/pr_land.py) - local merge, branch cleanup and dependabot sweep of a stage branch.
- [steps_dispatch.py](../agent-pipeline/tools/pipeline/steps_dispatch.py) - dispatch helpers of the per-task state machine.
- [steps_gate.py](../agent-pipeline/tools/pipeline/steps_gate.py) - escalation gate before the Sonnet dev.
- [steps_phase.py](../agent-pipeline/tools/pipeline/steps_phase.py) - parallel phase steps and the web-tester flow.
- [vibe_confine_rules.py](../agent-pipeline/tools/pipeline/vibe_confine_rules.py) - recursive-grep rewrite of the Vibe bash hook.
- [worktree_marks.py](../agent-pipeline/tools/pipeline/worktree_marks.py) - merged and review state of a job worktree.
- [worktree_refresh.py](../agent-pipeline/tools/pipeline/worktree_refresh.py) - refresh of a job worktree onto its stage branch.
- [worktree_setup.py](../agent-pipeline/tools/pipeline/worktree_setup.py) - seed of a fresh job worktree.
- [retro_gate_lines.py](../agent-pipeline/tools/retro/retro_gate_lines.py) - escalation, review-round, block and phase-size lines of the stage retro.
- [retro_waves.py](../agent-pipeline/tools/retro/retro_waves.py) - wave and tool-use numbers of the stage retro.
- [ask_index.py](../agent-pipeline/tools/search/ask_index.py) - index side of ask_code: ctags symbols, chunks and the embedding cache.

## Flow
1. [Dockerfile](../Dockerfile) builds the base image.
2. [run.sh](../run.sh) builds the profile chain, each layer on the image before it, and starts the container. Each result is cached under the profile names.
3. Inside the container, [entrypoint.sh](../entrypoint.sh) is the entry point.
4. On the host, `scripts/dev.sh` runs lint, format, mypy and the test suite through [ptest.py](../agent-pipeline/tools/ptest.py). [image_test.sh](../scripts/image_test.sh) runs the same suite in the image. [pr-gate.sh](../scripts/pr-gate.sh) runs both plus gitleaks as the pre-PR gate.
5. [sync-claude-config.sh](../scripts/sync-claude-config.sh) copies `agent-pipeline/` into `~/.claude` through [install-claude-config.sh](../scripts/install-claude-config.sh). It is a dry run unless `--apply` is given. `--compare` writes nothing and is the check the driver runs after a phase merge.
6. [host_agents.py](../scripts/host_agents.py) renders `agent-pipeline/agents/*.md` for the host. It is a dry run unless `--apply` is given.

## Entry points
- `run.sh` - start a session. `--here` mounts the current folder; `--rebuild` rebuilds the base and the profiles.
- `scripts/dev.sh` - the dev subcommands are listed in [scripts](modules/scripts.md).
- `scripts/pr-gate.sh` (`cs-pr-gate`) - the pre-PR gate. It never merges or pushes.
- [pipeline_auto.py](../scripts/pipeline_auto.py) - starts a planned stage or feature in auto permission mode (opt-in).
- [entry.py](../agent-pipeline/tools/pipeline/entry.py) - shared entry helpers for the pipeline entry points: the status-line formatter, the shared run flags, the open-phase resolver and the feature-level BLOCKED copy.

## Pipeline
The pipeline drives a planned stage. It checks the plan, dispatches one dev agent per task into a job worktree, reviews each result, merges the finished waves into the stage branch, runs the tests and audits, and opens the PR. Each part below keeps one job.

- Plan checks: [plan_check.py](../agent-pipeline/tools/pipeline/plan_check.py) (`check_stage`) runs the task-file checks. Each problem line starts with its kind token. [plan_problem.py](../agent-pipeline/tools/pipeline/plan_problem.py) (`KIND_LEVELS`) sets the level: an `error` fails `cs-plan check`, a `warn` never does. The per-task checks are in [plan_check_task.py](../agent-pipeline/tools/pipeline/plan_check_task.py).
- Model route: [e1.py](../agent-pipeline/tools/pipeline/e1.py) (`model_for`) picks the model of every dev and reviewer dispatch. Each dispatch starts on Haiku. Sonnet runs only on an E1 event (`e1_event`): the dev gate stayed red after the Haiku tries, the dev reported ESCALATE, a reviewer reported ESCALATE, or a fix-gate dev ended BLOCKED or its re-merge FAILed. Why: the cheap model goes first, and the stronger one only where a named failure shows it is needed.
- Review outcome: [steps_review.py](../agent-pipeline/tools/pipeline/steps_review.py) (`_after_reviewer`) decides what a reviewer report does next. A FAIL with a one-line exact fix (`is_exact_fix` in e1.py) gets one more review round. A plain FAIL goes to the lead. A FAIL whose only findings are nits becomes a PASS after the failed rounds (`is_nit_only_fail` in [verdicts.py](../agent-pipeline/tools/pipeline/verdicts.py)).
- Worktrees: [worktree.py](../agent-pipeline/tools/pipeline/worktree.py) creates the job worktrees and refreshes a job before it is rebased onto the stage. A retry on a moved stage rebuilds the job branch from the stage tip with `pick_commits`. The old branch tip is kept as a backup ref.
- Start: [graph_ready.py](../agent-pipeline/tools/pipeline/graph_ready.py) (`graph_ready`) is the pure readiness selection: a task starts once its depends are merged and its Predicted paths are free; a wave merges once all its tasks passed.
- PR ready: [pr_ready.py](../agent-pipeline/tools/pipeline/pr_ready.py) (`pr_ready`) is the pr-ready flow: the local gates and the CI wait run beside each other, and the PR is marked ready only after both are green.
- Plan checks: [plan_late_wave.py](../agent-pipeline/tools/pipeline/plan_late_wave.py) (`plan_late_wave`) errors on a task placed in a later wave than its depends need; [plan_hub_chain.py](../agent-pipeline/tools/pipeline/plan_hub_chain.py) (`plan_hub_chain`) warns on tasks chained only by one shared file.
- Merge: [graph.py](../agent-pipeline/tools/pipeline/graph.py) decides when each wave step runs. The steps are in [graph_merge_steps.py](../agent-pipeline/tools/pipeline/graph_merge_steps.py). A merge that already sits in the stage is recognised in [graph_merge_fix.py](../agent-pipeline/tools/pipeline/graph_merge_fix.py) and is not merged again.
- Release: the opt-in `release` section of `pipeline.json` bumps, tags and releases after the squash-merge. The rules are in [release.md](release.md).
- Gates: [testrun.py](../agent-pipeline/tools/testrun.py) runs each Test line inside one slot of the host-wide gate cap ([gate_slots.py](../agent-pipeline/tools/pipeline/gate_slots.py), the `gate_slots` setting).
- Driver exit: the driver keeps running the other ready tasks. It exits 4 (`EXIT_BLOCKED`, [layout.py](../agent-pipeline/tools/pipeline/configuration/layout.py)) only when nothing can run.
- Settings: named settings live in [literals.py](../agent-pipeline/tools/pipeline/configuration/literals.py) and are read with `tool_setting`. Each has a default. A `tool_settings` entry in `pipeline.json` or an env override `CS_<NAME>` replaces it. `pipeline.json` is overlaid by `pipeline.local.json` in the workspace, and then by the `PIPELINE_OVERRIDES` env JSON. The `pipeline.configuration` facade resolves names lazily; a new topic file must be listed in its `_SUBMODULES`.
- Test selectors: [plan_ptest.py](../agent-pipeline/tools/pipeline/plan_ptest.py) (`ptest_selector_problems`) checks that the test words of a `Test:` line match a test file, reading past wrapper words such as `cs-qrun --`.
- Task size: [planning.py](../agent-pipeline/tools/pipeline/configuration/planning.py) (`TASK_FILES_FAIL`) fails `cs-plan check` above 8 predicted files, so a task splits by seam before it is dispatched.
- Test line checks: [plan_testcmd.py](../agent-pipeline/tools/pipeline/plan_testcmd.py) (`check_test_comment`) rejects a `Test:` line that ends with a trailing ` #` comment, because the gate reads the comment as an argument. `check_gate_usage` checks the file paths a gate takes; the `path_flags` list of a `gate_usage` entry in `pipeline.json` names the flags a path may follow ([project.py](../agent-pipeline/tools/pipeline/configuration/project.py)).
- UI e2e plan check: [plan_check_publish.py](../agent-pipeline/tools/pipeline/plan_check_publish.py) calls `has_e2e_task` with `skip_fix=True`, so an audit-fix task never counts as the e2e task. The audit reads the same check in [audit_phases.py](../agent-pipeline/tools/pipeline/audit_phases.py): once the post-publish `cleanup` step has run, the e2e finding is not re-checked, because cleanup has deleted the task files it reads.
- BLOCKED retry hint: [cli_wave_ask.py](../agent-pipeline/tools/pipeline/cli_wave_ask.py) (`_ask_text`, `_retry_role`) prints the `orch.py retry --step` command. An agent step's retry adds `--note` (`RETRY_NOTE_FLAG` in [verdicts.py](../agent-pipeline/tools/pipeline/configuration/verdicts.py)); a merge or script step takes no note.

## Build and test commands
- Build images: `./run.sh --rebuild`.
- Checks: `scripts/dev.sh check` (ruff, format, mypy, public-words gate); `scripts/dev.sh test` (parallel tests); `scripts/dev.sh cov` (coverage); `scripts/dev.sh sec`, `dead`, `ccn`; `scripts/dev.sh links` (relative links and anchors in the docs).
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
- File and symbol locations come from `lp nav` (`outline`, `symbols`, `def`, `refs`). This file names symbols only; the per-module contracts carry `path:line` refs in their Public surface, taken from `grep -n`.
- What a change did belongs to the commit, the PR and the retro, not to these docs.
