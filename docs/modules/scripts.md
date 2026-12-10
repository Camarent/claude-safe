---
paths: [scripts/]
summary: host-side shell and Python helpers: dev checks, pre-PR gate, config install, config sync, agent rendering
---
# scripts

## Purpose
Host-side tools for the repo itself. Run from a checkout, never inside the container.
They check code, gate a branch before PR, and copy `agent-pipeline/` into `~/.claude`.

## Public surface
- `scripts/dev.sh` subcommands: `sync`, `check` (ruff, format, mypy, then the `public` gate), `public`, `fmt`, `fix`, `test` (alias `ptest`), `pytest`, `itest` (needs `PIPELINE_PROJECT_DIR`), `cov`, `covx` (opt-in trial: xdist parallel `pytest -n auto --cov`, coverage combined; `cov` stays on ptest.py, scripts/dev.sh:41), `covserial`, `dead`, `sec`, `ccn` (the default limit is 15; `-C N` and paths override it, and the default paths are `agent-pipeline/tools`), `links` (relative links and anchors in the docs), `clean`, `gate [--ext|--pytest]` (`--ext` runs check, dead, sec and ccn; `--pytest` runs the unit suite; no flag runs both). Gate run times are checked against the `gate_time_warn_s` setting; merge-only test files come from `merge_only_tests`.
- `public` (scripts/dev.sh:35) - the public-words gate, run by `python3 -I agent-pipeline/tools/public_words_baseline.py --check`. It scans every git-tracked text file for the configured forbidden words plus rule hits: `home-path` (a line holds a home-path prefix), `root-path` (a line holds a root-home path outside the one allowed root dir, unless the file is allow-listed), `private-name` (a lowercase token whose sha256 hex digest is one of the configured digests), `internal-path` (a tracked file under a configured path prefix, reported at line 0). `--check` exits 1 when a hit is not in the baseline (`docs/public-words-baseline.txt`); private-name and internal-path hits carry no line text, so they are never baselined and always fail `--check`. Scanner: [public_words.py](../../agent-pipeline/tools/pipeline/public_words.py) (`records` :81, `rule_records` :92, `hit_key` :52, `read_baseline` :57); driver: [public_words_baseline.py](../../agent-pipeline/tools/public_words_baseline.py) (`main` :74, `--write`/`--dry-run`/`--check`/`--words`).
- `scripts/pr-gate.sh` (no args; `cs-pr-gate` runs it). Pre-PR gate: host checks, then the container suite and gitleaks. The merge waits for the GitHub `ci` workflow.
- `scripts/image_test.sh [IMAGE]`. Runs the test suite in the image with the repo mounted read-only. The default image is `$GATE_IMAGE`, then `claude-safe:rust`.
- `scripts/sync-claude-config.sh [--apply|--compare|--list-stale] [REF]`. Syncs `~/.claude` from a git ref. A dry run by default: it lists the files that would be overwritten and the stale ones and writes nothing. `--apply` writes; replaced and stale files are moved into `~/.claude/.provision-backup/<UTC time>/`, never deleted, and what it installed is recorded in `~/.claude/.provision-manifest`. `--compare [REF]` writes nothing and blocks (exit 10) only when a file of the blocking groups (`agents`, `practices`) would be overwritten; a code-only difference is compared to the main branch and reported without blocking (exit 0). `--list-stale [REF]` writes nothing, prints only the stale files (manifest files REF no longer has and `~/.claude` still holds; `pl-*` generated agents are never stale), exit 10 when there are some. It refuses while a driver holds a `wave.lock`, except in `--compare` and `--list-stale`, which run even while a driver holds the lock.
- `scripts/host_agents.py [--home DIR] [--out DIR] [--prefix pl-] [--apply]`. Renders `agent-pipeline/agents/*.md` for the host. A dry run unless `--apply`.
- `scripts/pipeline_auto.py run NAME` (or `feature NAME`): execs `cs-wave` with the default flags and permission mode `auto`. It is opt-in. Arguments pass through unchanged. With no terminal on stdin and stdout it first prints the run-in-background note to stderr. This repo names a `launcher` in `pipeline.json`, so a bare `cs-wave run` without the auto flags in `WAVE_CLAUDE_FLAGS` is refused with exit 2 ([launcher_guard.py](../../agent-pipeline/tools/pipeline/launcher_guard.py)). Preview runs (`--dry-run`), `status` and `metrics` pass.
- `python3 -I agent-pipeline/tools/pipeline/prepare_repo.py [--dir D] [--dry-run | --check] [--add-worktrees]` (`main`, `agent-pipeline/tools/pipeline/prepare_repo.py:233`). Prepares a repo for the pipeline. `--check` writes nothing: it prints the missing adds as `missing:` lines plus the report lines, and exits 1 when any line is listed (0 and `ok` when prepared). `--dry-run` prints the adds only. `--add-worktrees` is not allowed with `--check`.

## Key files
- [dev.sh](../../scripts/dev.sh) - dev checks. All tool caches live in `./.uv`, or in `DEV_UV_DIR`.
- [pr-gate.sh](../../scripts/pr-gate.sh) - refuses on uncommitted tracked changes. Never merges or pushes.
- [host_agents.py](../../scripts/host_agents.py) - renders `agent-pipeline/agents/*.md` for the host: `lp` lines become Grep and Glob, `cs-*` names become wrapper paths.
- [install-claude-config.sh](../../scripts/install-claude-config.sh) - installs `~/.claude` from this checkout's `agent-pipeline/` (the legacy `.claude/` when that is absent). Rerunnable; it prints `skip claude-config: already done` when nothing changes.
- [sync-claude-config.sh](../../scripts/sync-claude-config.sh) - runs the install from a detached worktree of a git ref.
- [pipeline_auto.py](../../scripts/pipeline_auto.py) - starts a planned stage or feature in auto permission mode. It imports `pipeline.configuration` from `agent-pipeline/tools`.
- [ptest.py](../../agent-pipeline/tools/ptest.py) - the test runner for both `scripts/dev.sh` and `scripts/image_test.sh`. It imports the `pipeline` package from its own `agent-pipeline/tools`, so a job worktree runs its own pipeline code.
- [gitx.py](../../agent-pipeline/tools/pipeline/gitx.py) - `ignored(repo, paths)`: the paths git ignores. Shared by the plan checks.
- [task_text.py](../../agent-pipeline/tools/pipeline/task_text.py) - the shared task-file field parser (`field`, `lines`). It skips fenced code blocks.
- [plan_problem.py](../../agent-pipeline/tools/pipeline/plan_problem.py) - `Problem(kind, level, text)`. A str equal to its text that also carries its kind and level. `KIND_LEVELS` maps each kind to `ERROR` or `WARN`; an unknown kind is an error.
- [empty_tests.py](../../agent-pipeline/tools/pipeline/empty_tests.py) - stage gate: lists the test functions of a Python test file that assert nothing. A test that calls a same-file helper which asserts counts as checking (one level only).
- [prepare_repo.py](../../agent-pipeline/tools/pipeline/prepare_repo.py) - appends the pipeline's local files to the git excludes and the tracked `.gitignore`, the `.gitignore` lines of the detected languages, a git-excluded CLAUDE.md with `## Docs` and `## Conventions` sections (when the repo has a docs folder), and the `.gitattributes` lines. It only appends: an existing line is never changed or moved. It also reports (writes nothing) malformed audit lines, a missing `worktrees` setting and gate tools missing from PATH.
- [qrun_parts.py](../../agent-pipeline/tools/qrun_parts.py) - summary and excerpt parsers of a finished test command's output, used by the qrun wrapper. [cmd_guard_rules.py](../../agent-pipeline/tools/cmd_guard_rules.py) and [review_guard_rules.py](../../agent-pipeline/tools/review_guard_rules.py) hold the rules their guard scripts call; the guards keep the entry points.
- [worktree_setup.py](../../agent-pipeline/tools/pipeline/worktree_setup.py), [worktree_refresh.py](../../agent-pipeline/tools/pipeline/worktree_refresh.py) and [worktree_marks.py](../../agent-pipeline/tools/pipeline/worktree_marks.py) - seed, refresh and merged-state of a job worktree, split from the worktree module. `refresh` keeps the untracked files of the job worktree; a file that would collide with the rebase is moved aside, never deleted.
- [gate_slots.py](../../agent-pipeline/tools/pipeline/gate_slots.py) - the host-wide gate cap (`gate_slots`, 0 = no cap).
- [graph_merge_steps.py](../../agent-pipeline/tools/pipeline/graph_merge_steps.py) - the merge steps of a wave. [graph.py](../../agent-pipeline/tools/pipeline/graph.py) decides when they run.
- [cli_orch_verdicts.py](../../agent-pipeline/tools/pipeline/cli_orch_verdicts.py) - report verdicts for `orch.py`: the verdict of a finished agent, its reason, and one automatic retry of an unclear report. `wip_commit` commits the live job worktree under a WIP subject before a cut dev session is retried; `_auto_retry` runs the agent once more for an unclear verdict.
- [audit_format.py](../../agent-pipeline/tools/pipeline/audit_format.py) - audit brief builders: the audit prompt, its checklist and the re-audit clause.
- Split from [plan_check.py](../../agent-pipeline/tools/pipeline/plan_check.py): [plan_check_feature.py](../../agent-pipeline/tools/pipeline/plan_check_feature.py), [plan_check_notes.py](../../agent-pipeline/tools/pipeline/plan_check_notes.py), [plan_check_publish.py](../../agent-pipeline/tools/pipeline/plan_check_publish.py), [plan_check_stage.py](../../agent-pipeline/tools/pipeline/plan_check_stage.py), [plan_check_task_rules.py](../../agent-pipeline/tools/pipeline/plan_check_task_rules.py).
- [plan_check_test_lines.py](../../agent-pipeline/tools/pipeline/plan_check_test_lines.py) - plan-check rules for Test and Done lines: `check_test_lines` refuses a bracket grep in a Test line; `_done_paths` flags a file named in Done that is not in the predicted paths (report only).
- Split from [plan_files.py](../../agent-pipeline/tools/pipeline/plan_files.py): [plan_phases.py](../../agent-pipeline/tools/pipeline/plan_phases.py).
- Split from [plan_rules.py](../../agent-pipeline/tools/pipeline/plan_rules.py): [plan_rules_done.py](../../agent-pipeline/tools/pipeline/plan_rules_done.py), [plan_rules_gates.py](../../agent-pipeline/tools/pipeline/plan_rules_gates.py).
- Split from [steps.py](../../agent-pipeline/tools/pipeline/steps.py): [steps_dispatch.py](../../agent-pipeline/tools/pipeline/steps_dispatch.py), [steps_gate.py](../../agent-pipeline/tools/pipeline/steps_gate.py), [steps_phase.py](../../agent-pipeline/tools/pipeline/steps_phase.py).
- Split from [cli_wave.py](../../agent-pipeline/tools/pipeline/cli_wave.py): [cli_wave_ask.py](../../agent-pipeline/tools/pipeline/cli_wave_ask.py), [cli_wave_dry.py](../../agent-pipeline/tools/pipeline/cli_wave_dry.py), [cli_wave_lock.py](../../agent-pipeline/tools/pipeline/cli_wave_lock.py), [cli_wave_status.py](../../agent-pipeline/tools/pipeline/cli_wave_status.py). `_env_preflight` imports the `GATE_SMOKE_MODULES` in the gate env before a stage dispatches; a module that does not import writes a problem to `BLOCKED.md` and blocks the stage.
- Split from [cli_orch.py](../../agent-pipeline/tools/pipeline/cli_orch.py): [cli_orch_cmds.py](../../agent-pipeline/tools/pipeline/cli_orch_cmds.py).
- Split from [cli_plan.py](../../agent-pipeline/tools/pipeline/cli_plan.py): [cli_plan_batch.py](../../agent-pipeline/tools/pipeline/cli_plan_batch.py).
- Split from [pr_ops.py](../../agent-pipeline/tools/pipeline/pr_ops.py): [pr_checks.py](../../agent-pipeline/tools/pipeline/pr_checks.py), [pr_land.py](../../agent-pipeline/tools/pipeline/pr_land.py).
- Split from [phases.py](../../agent-pipeline/tools/pipeline/phases.py): [phases_publish.py](../../agent-pipeline/tools/pipeline/phases_publish.py), [phases_test.py](../../agent-pipeline/tools/pipeline/phases_test.py).
- Split from [audit_phases.py](../../agent-pipeline/tools/pipeline/audit_phases.py): [audit_web_phases.py](../../agent-pipeline/tools/pipeline/audit_web_phases.py).
- Split from [briefs.py](../../agent-pipeline/tools/pipeline/briefs.py): [briefs_leads.py](../../agent-pipeline/tools/pipeline/briefs_leads.py), [briefs_notes.py](../../agent-pipeline/tools/pipeline/briefs_notes.py). `commit_early_note` (`briefs.py`) is the dev brief line that tells the dev to commit each part that passes its Test line at once.
- Split from [claude.py](../../agent-pipeline/tools/pipeline/claude.py): [claude_proc.py](../../agent-pipeline/tools/pipeline/claude_proc.py).
- Split from [vibe_confine.py](../../agent-pipeline/tools/pipeline/vibe_confine.py): [vibe_confine_rules.py](../../agent-pipeline/tools/pipeline/vibe_confine_rules.py).
- Split from [retro_numbers.py](../../agent-pipeline/tools/retro/retro_numbers.py): [retro_gate_lines.py](../../agent-pipeline/tools/retro/retro_gate_lines.py), [retro_waves.py](../../agent-pipeline/tools/retro/retro_waves.py).
- Split from [localdev.py](../../agent-pipeline/tools/localmodel/localdev.py): [localdev_pack.py](../../agent-pipeline/tools/localmodel/localdev_pack.py), [localdev_prompt.py](../../agent-pipeline/tools/localmodel/localdev_prompt.py).
- Split from [agent_files.py](../../agent-pipeline/tools/localmodel/agent_files.py): [agent_files_rules.py](../../agent-pipeline/tools/localmodel/agent_files_rules.py).
- Split from [plan_context.py](../../agent-pipeline/tools/localmodel/plan_context.py): [plan_context_parts.py](../../agent-pipeline/tools/localmodel/plan_context_parts.py).
- Split from [ask_code.py](../../agent-pipeline/tools/search/ask_code.py): [ask_index.py](../../agent-pipeline/tools/search/ask_index.py).

## Invariants and gotchas
- Launch note: start the driver (`scripts/pipeline_auto.py`, `cs-wave`) through the Bash tool with `run_in_background`, never a plain `&`: with no terminal the launcher prints its launch note and a plain `&` ends the stage with its session.
- `dev.sh` uses `UV_PYTHON_PREFERENCE=only-system`: it never downloads an interpreter.
- A worktree's `.uv` is a symlink to the main checkout's venv; `dev.sh sync` prints a shared-venv notice and syncs through the link into that venv.
- `pr-gate.sh` scans a copy of the tracked files and the untracked files that are not ignored, so ignored data is not walked.
- Task Type survives cleanup: [plan_files.py](../../agent-pipeline/tools/pipeline/plan_files.py) (`task_type_of`) reads the task file's `Type:` while the file exists, else the type field of the task's TASKS.md row. A row with no type behaves as `code`.
- [host_agents.py](../../scripts/host_agents.py) imports [cmdindex.py](../../agent-pipeline/tools/pipeline/cmdindex.py); the wrappers must exist (`gen-bin`), or it stops with an error.
- Sync guard: `--apply` writes only when this checkout is on the main branch. A named REF is synced from its own commit, so `--apply --ref REF` is allowed from any branch.
- Test line parse: `ptest` reads the test words of a `Test:` line past wrapper words such as `cs-qrun --`, and the plan check rejects a trailing ` #` comment on that line (`check_test_comment` in [plan_testcmd.py](../../agent-pipeline/tools/pipeline/plan_testcmd.py)), since the gate would pass it as an argument.
- Gate usage: a `gate_usage` entry in `pipeline.json` may list `path_flags`; `check_gate_usage` fails a Test line that passes a file path to that gate without one of those flags before it. The setting is described in [project.py](../../agent-pipeline/tools/pipeline/configuration/project.py).
- Retry text: a BLOCKED step's suggested `orch.py retry --step` carries `--note` only for an agent step (dev or reviewer); a merge or script step has no note. See `docs/ARCHITECTURE.md` under "Pipeline".

## Error handling policy
An `except` that swallows an error needs one of three things:
- Re-raise when the caller must see the failure.
- Return an error value or status that the caller reports (for example status `crash`, or exit code 3).
- Call `swallowed(where, exc)` when the failure is best-effort and the code goes on. It leaves one `swallowed in <where>` line on stderr. `swallowed` is in [util.py](../../agent-pipeline/tools/pipeline/util.py).

A silent `except` with no reason is a bug. When a silent swallow stays on purpose, put `# KEEP: <reason>` on the `except` line. The reason says why the failure may be dropped.

## Plan check kinds
Each plan problem line starts with its kind token. The level comes from `KIND_LEVELS` in [plan_problem.py](../../agent-pipeline/tools/pipeline/plan_problem.py): an `error` fails `cs-plan check`, a `warn` never does. Read `KIND_LEVELS` for the current kinds; this doc does not copy the list.

## Depends on / used by
- Depends on: [ptest.py](../../agent-pipeline/tools/ptest.py), `agent-pipeline/tools/tests/`, [cmdindex.py](../../agent-pipeline/tools/pipeline/cmdindex.py), [Dockerfile](../../Dockerfile), `profiles/`, the `claude-safe:rust` image (docker), `uv`, `flock`, `git`.
- Used by: [README.md](../../README.md) (dev and release steps: `scripts/dev.sh`, `scripts/pr-gate.sh`, `scripts/sync-claude-config.sh`). The release step's rules are in [release.md](../release.md).
