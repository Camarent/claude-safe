# Architecture

## What it is
claude-safe runs Claude Code in a throwaway Docker container. Only the folder you mount is reachable from the host (`README.md:5-6`).
The repo builds the base image and optional toolchain layers, provides host-side dev and release scripts, and carries the pipeline under `.claude/` (agents, tools, practices; not an index module, see `README.md` and `docs/decisions.md`, whose "Cite verify" section records the orch.jsonl cite check).

## Modules
- [scripts](modules/scripts.md) - host-side dev checks, pre-PR gate, config install and sync, agent rendering.
- [profiles](modules/profiles.md) - two optional toolchain layers (`profiles/*.Dockerfile`) stacked on the base image.

## Flow
1. `Dockerfile` builds the base image (`FROM node:lts-trixie-slim`, `Dockerfile:6`).
2. `run.sh` builds the profile chain: `claude-safe` -> `claude-safe:<p1>` -> ... (`run.sh:163`, `run.sh:211`), then starts the container (`README.md:27-29`).
3. Inside the container, `entrypoint.sh` is the entry point (`Dockerfile:193`).
4. Host side, `scripts/dev.sh` runs lint, format, mypy and the test suite (`ptest.py`); `scripts/image_test.sh` runs the same suite in the image; `scripts/release.sh` runs both plus gitleaks as a pre-PR gate.
5. `scripts/sync-claude-config.sh` runs `scripts/install-claude-config.sh` to copy `.claude/` into `~/.claude`: a dry run by default (no flag; it passes `--dry-run` to `install-claude-config.sh`), which only lists the files it would overwrite; `--apply` writes. D6: after a phase merge the driver runs `pipeline_install_check` (`install_check` in `.claude/tools/pipeline/cli_feature.py`); this repo sets `scripts/sync-claude-config.sh --compare {work_branch}`, and a nonzero exit blocks before the next phase. `install_check` skips the sync (prints `install check skipped: driver of <stage> running`, returns None) while another stage's driver holds its `wave.lock`, since that driver switches branches in the main checkout; the own stage's lock does not count.
6. `scripts/host_agents.py` renders `.claude/agents/*.md` for the host (dry run unless `--apply`).

## Entry points
- `run.sh` - start a session. `--here` mounts `$PWD`; `--rebuild` rebuilds base and profiles (`README.md:27-29`).
- `scripts/dev.sh` - subcommands listed in `modules/scripts.md`; dispatch at `scripts/dev.sh:27`.
- `scripts/release.sh` - pre-PR gate; never merges or pushes (`scripts/release.sh:2-3`).
- `scripts/host_agents.py` - agent rendering; `main` at `scripts/host_agents.py:115`.
- `scripts/pipeline_auto.py` - starts a planned stage or feature in auto permission mode (opt-in); `main` at `scripts/pipeline_auto.py:45`. A repo that names a `launcher` in `pipeline.json` refuses a bare `cs-wave run` without the auto flags (`.claude/tools/pipeline/launcher_guard.py`, checked in `cli_wave.main`).
- Stage gates: `docs_impact.py` (stale doc check) and `empty_tests.py` (assert-free test check) under `.claude/tools/pipeline/`; see `modules/scripts.md`.
- Shared entry helpers: `.claude/tools/pipeline/entry.py` holds the status-line formatter, the shared run flags, the open-phase resolver and the feature-level BLOCKED copy used by the pipeline entry points. For `run NAME`, `orch.py NAME` resolves its open phase through `entry.resolve_open_phase`; `cs-wave run NAME` picks the open phase through `plan_files.next_open_phase`.

## Build and test commands
- Build images: `./run.sh --rebuild` (`README.md:29`).
- Checks: `scripts/dev.sh check` (ruff, format, mypy); `scripts/dev.sh test` (parallel tests); `scripts/dev.sh cov` (coverage); `scripts/dev.sh sec`, `dead`, `ccn` (`scripts/dev.sh:3`).
- Container suite: `scripts/image_test.sh [IMAGE]`.
- Pre-PR gate: `scripts/release.sh`.
- Setup: `scripts/dev.sh sync` needs `uv` and a system Python 3.11+ (`README.md:201`).
- Tests of the pipeline live in `.claude/tools/tests/`.
- Test runner guard: `.claude/tools/ptest.py` (`unmatched_patterns`) fails the run when a test pattern matches no file in the tests folder, so a missing named test file cannot pass silently. A run from a job worktree imports that worktree's own `.claude/tools` pipeline code, not the main checkout's (`.claude/tools/ptest.py:20`).
- Test-line selector check: `.claude/tools/pipeline/plan_ptest.py` (`ptest_selector_problems`) checks every test word of a `scripts/dev.sh test` line, and reads past the wrapper words first (`cs-qrun --`, `qrun.py --`, `snip run --`, a `timeout N` or `env VAR=x` prefix, `uv run`), so a missing selector behind a wrapper is reported at plan time as `ptest selector <pattern> matches no test file`.
- Affected tests: the dev and reviewer briefs (`.claude/tools/pipeline/briefs.py`, `affected_note`) name the task's `Affected tests:` as a hint only, and tell the dev to run `.claude/tools/pipeline/affected.py` on its changed modules after the Test line passes.
- Dev gate settings (pipeline.json): `dev_gate_full_cmds` lists the full-gate commands a dev must not run in its own Bash call (`.claude/tools/pipeline/dev_gate_audit.py` warns on them; `[]` = none). `dev_format_cmd` (default none, this repo `scripts/dev.sh fmt`) is the formatter the dev brief names for the files the dev changed (`briefs.py`, the dev brief text).

## Pipeline model route and tool settings
- Model route: `.claude/tools/pipeline/e1.py:117` (`model_for`) decides every dev and reviewer model. Each dispatch starts on Haiku. Sonnet runs only when an E1 event holds (`.claude/tools/pipeline/e1.py:106`, `e1_event`): (a) the dev gate stayed red after the Haiku tries, (b) the dev reported ESCALATE, (c) a reviewer reported ESCALATE, (d) a fix-gate dev ended BLOCKED or its re-merge FAILed.
- Exact-fix round: `.claude/tools/pipeline/e1.py:38` (`is_exact_fix`) is true for a reviewer FAIL that carries a one-line `EXACT-FIX: <file>:<line> <text>`. `.claude/tools/pipeline/steps_review.py` (`_after_reviewer`, line 49) gives such a FAIL one more review round (within `extra_rounds`); a plain FAIL still goes to the lead.
- Skipped audit: `.claude/tools/pipeline/audit_phases.py` (`audit_verdict`) returns no verdict for an audit the owner skipped (its newest event is a skip), so that audit's FIXES list starts no fix round.
- Re-audit scope: `.claude/tools/pipeline/audit_phases.py` (`_reaudit_clause`, line 342) tells a re-audit to review only the findings of the prior report and the diff of the fix commits made since it.
- Acceptance verdict: `.claude/tools/pipeline/acceptance.py` (`run`) returns `DONE` when every command passed, and `PASS-WITH-MANUAL` when they passed and `eyes:` (MANUAL) items remain.
- Merge-fix superset: `.claude/tools/pipeline/graph.py` (`_superset`, used by `_merge_wave`) reads a merge-fix report whose `RESOLVED:` lines all say `target: superset` as "the stage already holds the job" only when git confirms it; the wave merge is then recorded DONE, with no Haiku re-merge.
- Driver exit: the driver keeps running other ready tasks and exits 4 (`EXIT_BLOCKED`, `.claude/tools/pipeline/configuration/layout.py:16`) only when nothing can run.
- Configuration facade: `pipeline.configuration` resolves names lazily via module `__getattr__`; the first submodule in `_SUBMODULES` that defines a name wins, and a new topic file must be listed there (guarded by `tests/test_configuration_facade_guard.py`).
- Tool settings: `.claude/tools/pipeline/configuration/literals.py:83` (`_SETTINGS`) holds the named settings (timeouts, the usage-limit recheck slice `limit_recheck_s`, origin remote, price table), each with a default. An env override `CS_<NAME>` (`.claude/tools/pipeline/configuration/literals.py:15`) or the `tool_settings` object in `pipeline.json` (`.claude/tools/pipeline/configuration/literals.py:14`) replaces the default. Read them with `tool_setting` (`.claude/tools/pipeline/configuration/literals.py:106`).
- Research hint: `.claude/tools/pipeline/plan_research_hint.py` (`check_research_hint`) warns (`research-hint:`, never an error) on each task whose Goal or Done names a fact the repo may lack and that depends on no `Type: research` task. `.claude/tools/pipeline/plan_check.py` (`check_stage`) runs it with the other task-file checks. The architect trigger table sits under the Research task bullet in `.claude/agents/architect.md`.
- Needs check: `.claude/tools/pipeline/plan_needs.py` (`check_needs`) reads `Needs: <repo path> :: <literal>` lines of a task file and reports `plan-gap:` when the path is missing or lacks the literal, unless a task in its depends lists that path in Predicted paths. `.claude/tools/pipeline/plan_check.py` (`check_stage`) runs it with the other task-file checks.
- Carried notes: `.claude/tools/pipeline/plan_check.py` (`_carried_problems`) requires a `## Carried from earlier phases` bullet per item. The later-notes file in the workspace root (`LATER_NOTES_PATH`, `.claude/tools/pipeline/configuration/layout.py`) also feeds it: `_later_notes_problems` reports `carried-notes:` for each of its bullets that names a path of the stage with no task-N or not-needed bullet.
- Test root: `.claude/tools/pipeline/plan_testroot.py` (`check_vitest_root`) reports `testroot:` when a vitest `Test:` line names a path that repeats the vitest root of its runner (pipeline.json key `test_roots`, list of `{runner, root}`). `plan_check.py` (`_task_file_problems`) runs it with the other task-file checks.
- Regex clause plan check: `.claude/tools/pipeline/plan_regex_clause.py` (`check_regex_clause`, called from `_task_file_problems` in `plan_check.py`) reports `regex-anchor:` (error) when a `Test:` or `Done:` grep regex over a folder, a `docs/` glob or several files has no anchor (`^`, `\b`, `\<`, `\>`, a full `path:line`) and no `-F`.
- Gate mode: `.claude/tools/pipeline/plan_gatemode.py` (`check_gate_modes`) reports `gatemode:` when a final gate runs a script whose header lists modes but names no mode flag.
- Test wrap: `.claude/tools/pipeline/plan_testwrap.py` (`check_test_wrap`) reports `testwrap:` when a `Test:` line matches a pipeline.json key `test_wrap` rule (`{match, require, use}`) and lacks its `require` text; the error names the `use` wrapper. `plan_check.py` (`_task_file_problems`) runs it with the other task-file checks; `TestWrapStage` in `.claude/tools/tests/test_plan_prereq.py` covers that wiring through `check_stage`.
- Docs impact plan check: `.claude/tools/pipeline/plan_docs_impact.py` (`check_docs_impact`) reports `docs-impact:` when a doc that cites a non-doc Predicted path of a task is not itself in that task's Predicted paths and no doc-only task of the stage lists it. It reuses the stage gate's doc scan (`.claude/tools/pipeline/docs_impact.py`, `doc_files`, `_cited_paths`), skips its exempt globs, and honours `plan_off`. `plan_check.py` (`_task_file_problems`) runs it with the other task-file checks.
- Publish recipe plan check: `.claude/tools/pipeline/plan_check.py` (`publish_recipe_problems`, called from `check_stage`) reports `publish-recipe:` (error) when a URL of a `PUBLISH:` line in the stage TASKS.md has no `publish` entry in pipeline.json. A bad publish config yields none.
- Shared docs plan check: `.claude/tools/pipeline/plan_docs_share.py` (`shared_docs_problems`, called from `check_stage` in `plan_check.py`) reports `docs-shared:` (error) when two tasks of one wave both cite the same docs file (a token under `docs/` or ending `.md`, anywhere in the task file except a Do-not-touch line). Tasks of different waves are not compared.
- OpenAPI pin plan check: `.claude/tools/pipeline/plan_openapi_pin.py` (`check_openapi_pin`, called from `_task_file_problems` in `plan_check.py`) reports `openapi-pin:` (error) when a task that adds an API route has a `Test:` line that runs the pin test of the `openapi_pin` setting before any earlier-wave task holds the regeneration marker. The reader is `openapi_pin` in `.claude/tools/pipeline/configuration/project.py`; an absent or empty setting turns it off.
- Retro gate stats: `.claude/tools/retro/gate_stats.py` (`stats`, `lines`) groups the gate_cmd records of a feature by gate time level (unit, merge, full) into runs, skipped runs, median and p90 seconds and the limit; `feature_retro.py` (`gate_lines`) prints one line per group. `lsp_health_line` (same file, `feature_retro.py`) adds `language server: N nav calls failed or fell back` when the lp usage log holds failed `nav` calls (rc not 0); it prints nothing when healthy.

## Pipeline module splits
Five pipeline modules hold code moved out of older modules. Each old module re-exports the moved names, so old import paths keep working.
- `.claude/tools/pipeline/worktree_base.py:24` (`git`): git helpers, manifest lock and write, link layout, base branch. `worktree.py` re-exports these names (`.claude/tools/pipeline/worktree.py:21`).
- `.claude/tools/pipeline/worktree_merge.py:35` (`_git_version`): git version and `merge-tree` checks, unmerged-file queries. `worktree.py` re-exports these names (`.claude/tools/pipeline/worktree.py:78`).

- `.claude/tools/pipeline/plan_check_task.py` (`_lint`): per-task plan checks (test refs, cites, existence of named defs/files, commands, paths). `plan_check.py` re-exports them (`.claude/tools/pipeline/plan_check.py`, `from .plan_check_task import`). The test scan skips the directories in `PLAN_TEST_SCAN_SKIP_DIRS` (`.claude/tools/pipeline/configuration/planning.py`: `.git`, `node_modules`, `target`, the work dir, `dist`, `__pycache__`, `.wt`, `.venv`, `.uv`), so vendored or job-worktree tests do not count as unplanned.
- `.claude/tools/pipeline/steps_history.py:10` (`history`): event history, retry and report queries. `steps.py` re-exports them (`.claude/tools/pipeline/steps.py`, `from .steps_history import`).
- `.claude/tools/pipeline/steps_review.py` (`_extra_round`, `_after_reviewer`, `_nit_pass`, `_plan_fix`, `_docfix_dispatch`): review-outcome branching after a reviewer report. `steps.py` re-exports them (`.claude/tools/pipeline/steps.py`, `from .steps_review import`).
- `.claude/tools/pipeline/pr_ops.py` (`stage_pr_merged`, `_ready`, `_merge`): `stage_pr_merged` asks `gh pr list --head <work branch> --state all` and reports whether that PR is MERGED; the stage run (`cli_wave.py`, `_closed_by_merged_pr`) closes the stage out before it reads the plan when it is. A stage with tasks closes out only on a cleanup DONE report written at or after the mtime of TASKS.md (`_cleanup_done`); an older cleanup event from before a re-plan does not, and the run goes on. With `ci_available` false the pr-ready and master-merged steps skip the CI wait and merge on the green local gates. `_merge` runs one `gh pr update-branch` and one retry when the squash merge is refused because the head branch is behind its base (`_update_and_retry`: waits until the head sha moves, then the checks gate); a second refusal raises `Blocked` with both outputs, any other merge error raises at once. `_gates_gate` (before the push) counts a red gate green when its failing test files pass alone (`_settles_alone`, which logs the flake with `record_flake`; still red alone stays red).
- `.claude/tools/pipeline/pr_release.py:15` (`_release_level`): version bump, release tag and GitHub release of a stage branch. `pr_ops.py` re-exports them (`.claude/tools/pipeline/pr_ops.py:44`). Shared git and gh helpers sit in `.claude/tools/pipeline/pr_base.py`, which both import. `pr_ops.skipped_notes` lists the timed-out steps skipped with a note, for the PR body. `pr_release.py` imports only `pr_base` and `pr_mode`, never `pr_ops`, so there is no import cycle.

Settle rule (`.claude/tools/pipeline/graph.py`, `_unsettled_action`, called in `decide` before the closing phases): the final steps (tests, audits, pr-ready, master-merged, branch-cleanup) wait while a task that has events still has a step open (a retry after its wave merged, or an ask); that step runs first. Tasks with no events yet are left to their wave.

Task Type after cleanup (`.claude/tools/pipeline/plan_files.py`, `task_type_of`, the one helper; `steps.py` `_task_type` and `testrun.py` `_webtest` call it, and `is_research`, `is_webtest` and `is_report` read it): the Type comes from the task file's `Type:` header while the file exists; cleanup deletes task files, so the `type` of the task's TASKS.md row (`.claude/tools/pipeline/plan_files.py`, `bullet`, writes ` - type: <Type>`; `ROW_TYPE` in `plan_files.py` is the one regex, and `tasks.py`, `_task_row`, reads it through it) answers instead. A settled research, webtest or report task therefore stays settled after cleanup. A TASKS.md with no type on its rows falls back to `code`, as before.

Merge skip (`.claude/tools/pipeline/graph.py`, `_merge_wave`, `_wave_merge_skipped`): `orch.py skip --step merge-w<N>` closes that wave's merge for good, late batches included, and `_unmerged_done` no longer counts the wave's tasks as unmerged. `_merge_wave` also dispatches nothing when every job branch is already in the work branch (`_already_merged`) and the merge step has no history.

Worktree setup (`.claude/tools/pipeline/worktree.py`, `_run_setup`): after the `worktree_setup` commands, each file matched by the `worktree_requirements` globs (`_requirement_steps`, setting in `.claude/tools/pipeline/configuration/defaults.py`) is installed into the job venv with `python -m pip install -r`, run with the venv python of the `worktree_venv_python` setting (default `.venv/bin/python` under the worktree root). A missing file is skipped; a failing install fails the setup like a failing setup command.

Retry refresh (`.claude/tools/pipeline/worktree.py`, `refresh`): before a job branch is rebased onto the stage, its own commits whose patch is already on the stage branch under another sha (cherry-pick or merge fix; `rev-list --cherry-pick --right-only`) are not replayed. A job whose commits are all on the stage is not rebased; a job commit not on the stage is still rebased.

## Retry rebuild
- `.claude/tools/pipeline/worktree.py` (`pick_commits`, line 283) rebuilds the job branch from the stage tip and cherry-picks the job's own commits; `cli_orch.py` (`_moved_or_pick`) calls it in the same `orch.py retry` call when a rebase conflicts on a moved stage. The old branch tip is kept as a backup ref.

## Shared state
- Tool caches and venv: `./.uv` in the checkout, or `DEV_UV_DIR` (`scripts/dev.sh:10`).
- Pipeline stage state is runtime data, kept in an ignored work folder, not in the repo.
- Browser profile: `browser-profile/` on the host, mounted into the container (`README.md:43`).

## Docs
- Per-module contracts: `docs/modules/<slug>.md`; index: `docs/INDEX.md` (generated by `cs-docs-index`).
