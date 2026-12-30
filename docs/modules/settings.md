# settings

Two kinds of settings feed the pipeline: project settings (the `project()` reader of the configuration package) and per-PC local files (kept out of the repo).

## Project settings: override order

`project()` builds one config dict. Later sources win, key by key:

1. Defaults: `PROJECT_DEFAULTS`.
2. Shared project file: `pipeline.json` in the workspace (tracked in git).
3. Machine-local project file: `pipeline.local.json` in the workspace (git-ignored; `LOCAL_CONFIG_FILE`).
4. Override env variable: `PIPELINE_OVERRIDES` (`ENV_OVERRIDES`), a JSON object read from the environment.

A missing file or an unset variable adds nothing. A broken JSON file or a non-object raises `ConfigError` and names its source.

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

### Limits of a slow or fast project

All are keys of `tool_settings`; env `CS_<NAME>` wins (for example `CS_SLOW_PASS_WARN_S`). `LIMIT_SETTINGS` lists them: `limit_env` carries them into a folder with no `pipeline.json`, such as a job worktree. A time-out text names the setting and its value.

| Setting | Default | Limits |
|---|---|---|
| `script_timeout_s` | 1800 | one script step, and one gate or test command in a driver run; env `ORCH_SCRIPT_TIMEOUT` wins |
| `acceptance_timeout_s` | 900 | one acceptance command; a step run by hand, outside a driver run, stops each command at 540 |
| `long_cmd_timeout_s` | 900 | one install check, screenshot run, extra-tool install or local dev test run |
| `pr_gate_timeout_s` | 1800 | one gate of the pr-ready step; a gate behind `cs-qrun` is held to `script_timeout_s` too |
| `mutation_gate_timeout_s` | 300 | one mutation check of a reviewer; a value above 540 acts as 540, because the agent tool stops a command at 600 |
| `session_timeout_s` | 1800 | one agent session; env `WAVE_TIMEOUT` wins |
| `gate_group_max_workers` | 4 | commands of one `parallel` gate group at the same time |

A name in `tool_settings` that no tool reads gives one warning line on stderr. The 540 s cap of a command outside a driver run is no setting.

When a repo folder holds its own `pipeline.json`, the limits of the workspace hold, not those of the inner file. The driver's limit of a script step grows with the command limit of that step (`STEP_COMMAND_LIMITS`); the text of a stopped step names the setting.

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
