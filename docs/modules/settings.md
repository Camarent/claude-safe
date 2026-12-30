# settings

Two kinds of settings feed the pipeline: project settings (the `project()` reader of the configuration package) and per-PC local files (kept out of the repo).

## Project settings: override order

`project()` builds one config dict. Later sources win, key by key:

1. Defaults: `PROJECT_DEFAULTS`.
2. Shared project file: `pipeline.json` in the workspace (tracked in git).
3. Machine-local project file: `pipeline.local.json` in the workspace (git-ignored; `LOCAL_CONFIG_FILE`).
4. Override env variable: `PIPELINE_OVERRIDES` (`ENV_OVERRIDES`), a JSON object read from the environment.

A missing file or an unset variable adds nothing. A broken JSON file or a non-object raises `ConfigError` and names its source.

### Test and check commands
The project names its own commands; none is assumed. `{files}` stands for the test files.

| Setting | Default | Effect |
|---|---|---|
| `affected_test_cmd` | none | runs named test files: the changed tests of a job, the related tests, the `Affected tests:` line |
| `affected_source_root` | `.` | the folder whose Python imports are searched for the tests of a changed file |
| `final_files_cmd` | none | runs the failed tests of the final test or of a pull-request gate alone; without it there is no flaky rerun |
| `preflight_solo_rerun` | none | runs the failed tests of a red base alone, by `{ids}` or `{files}` |
| `docs_links_cmd`, `dev_gate_full_cmds` | none | the docs link check; the full gate commands a dev must not run |
| `dev_fix_cmd` | none | autofix before the commit; `{files:go}` or `{files:ts,tsx}` gives a tool its own files only, and a part of a `&&` chain with no such file is left out |

- Four settings had a value from claude-safe once: `docs_links_cmd`, `dev_gate_full_cmds`, `preflight_solo_rerun` and `affected_source_root`. When the project holds `scripts/dev.sh` and does not set one, each start of the driver and `prepare-repo` print a line, until the project sets it (also to an empty value).
- What `{files}` becomes depends on the runner: paths for most, package folders for `go test {files}`, targets for `cargo test {files}`, a name pattern for `ctest --test-dir build -R {files}` (each test named as its source file).
- In `sh -c '...'` the runner of the string decides. An npm script runs what `package.json` says, and `-w`, `--workspace` or `--prefix` makes the paths relative to that package.
- A Cargo target is read from `[[test]]` in `Cargo.toml`; one whose `required-features` the command does not turn on is left to the phase gate.
- A command that hides its runner (a project script) gets the paths. A C++ project gives such a script when the tests must be built first: `ctest` runs what is there.
- A base worktree is made ready with `seed_build` and `worktree_setup`, as a job worktree is.

### Entry settings
Names and defaults: `configuration/entry_flow.py`. Each switch set to false gives the flow without that step. They act only in a feature made from backlog entries, `fix_class_check` and the auditor budgets everywhere.

| Setting | Default | Effect |
|---|---|---|
| `entry_briefs` | true | entry line and card in the dev, reviewer, audit and fix-plan briefs |
| `entry_probe` | true | a probe writes each entry's card before the plan; `probe_model`, `probe_max_budget_usd` |
| `entry_examiner` | true | one examiner per entry in the last phase; `examiner_model` |
| `examiner_unchecked_blocks` | false | a scenario an examiner could not run asks the lead; false shows it and goes on |
| `examiner_unexamined_stays` | true | an entry of which an examiner could run nothing stays in the backlog, blocked, when the loop lands it; false closes it like any other |
| `entry_pairs_examiner` | false | one more examiner for how the entries meet; not measured yet |
| `entry_session` | false | a dev goes on in the session of the same entry; `entry_session_max_context`; the plan check then warns of side-by-side tasks (`entry-split:`); not measured yet |
| `off_entry_security_blocks` | true | a critical or high security finding outside the entries asks for a fix; false files it to the backlog |
| `fix_class_check` | true | a fix task names its fault class and covers the other sites |
| `auditor_max_budget_usd`, `auditor_escalate_max_budget_usd` | 2.5, 6.0 | cost budget of an auditor or examiner session, and of the Opus rerun; 0 = none |

### Host and plan settings

| Setting | Default | Effect |
|---|---|---|
| `lang_allow` | Go: `go`, `gofmt`, `golangci-lint` | Bash commands a session may run besides the allowlist, per language found in the repo root (`LANG_MARKERS`; Go: `go.mod` or `go.work`); a value must be a list of patterns, any other value allows nothing and is logged; `{}` = none |
| `plan_gap_fix` | true | gaps left after the fix round of a plan review get one more step for just these gaps; false = the plan ends with them |
| `tool_settings.test_worker_mb` | 512 | free memory one test worker needs in the pool all test runs share (`worker_pool`); 0 = no pool |
| `tool_settings.run_memory_share` | 0.4 | share of the host memory one test run may hold |

### `early_plan`

Plans the next phase while the current one runs ([flow](flow.md), section 1). Default: off (`EARLY_PLAN_SETTING` in `PROJECT_DEFAULTS`). This repo sets it on in `pipeline.json`.

To switch it off for the repo, set `"early_plan": false` in `pipeline.json`. To switch it off on one PC only, set the same key in `pipeline.local.json`.

## Per-PC local files (task-1 overlay)

These files live in `~/.config/claude-safe/`, outside the checkout, so each PC keeps its own values:

- `gitconfig`: this PC's git identity (`user.name`, `user.email`). When the checkout has no identity, the sync in `scripts/install-claude-config.sh` refuses to run until this file sets one.
- `settings-overlay`: optional JSON of this PC's auto-mode rules, `{"autoMode": {"allow": ["<rule>"]}}`. `local_settings.py` appends its entries to the installed `settings.json`. No file means no change.

Setup commands:

```
git config -f ~/.config/claude-safe/gitconfig user.name "<your name>"
git config -f ~/.config/claude-safe/gitconfig user.email "<your email>"
```

Write `~/.config/claude-safe/settings-overlay` with the JSON above (optional). Then run `scripts/install-claude-config.sh`.
