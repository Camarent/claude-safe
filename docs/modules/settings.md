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
Names and defaults: `configuration/entry_flow.py`. Each switch set to false gives the flow without that step. They act only in a feature made from backlog entries, `fix_class_check` everywhere.

| Setting | Default | Effect |
|---|---|---|
| `entry_briefs` | true | entry line and card in the dev, reviewer, audit and fix-plan briefs |
| `entry_probe` | true | a probe writes each entry's card before the plan; `probe_model`, `probe_max_turns` |
| `entry_examiner` | true | one examiner per entry in the last phase; `examiner_model`, `examiner_max_turns` |
| `examiner_unchecked_blocks` | false | a scenario an examiner could not run asks the lead; false shows it and goes on |
| `examiner_unexamined_stays` | true | an entry of which an examiner could run nothing stays in the backlog, blocked, when the loop lands it; false closes it like any other |
| `entry_pairs_examiner` | false | one more examiner for how the entries meet; not measured yet |
| `entry_session` | false | a dev goes on in the session of the same entry; `entry_session_max_context`; the plan check then warns of side-by-side tasks (`entry-split:`); not measured yet |
| `off_entry_security_blocks` | true | a critical or high security finding outside the entries asks for a fix; false files it to the backlog |
| `fix_class_check` | true | a fix task names its fault class and covers the other sites |

### Turn caps

A session that checks work ends at a turn cap, never at a sum of money, because the same sum buys different work on each model. Code: `turn_caps.py`.

The cap is the base of the role plus `turn_cap_step` turns per full `turn_cap_lines` changed lines, at most `turn_cap_max`. Git counts the lines (added and deleted) of the stage range for an auditor or examiner, and of the job branch for a reviewer. Without a diff to measure (a probe) the base stays. The brief names the cap. From three quarters of it a hook (`turn_warning.py`, passed with `--settings`) tells the session after each tool call to write its report and to list what it did not check.

| Setting | Default | Effect |
|---|---|---|
| `auditor_max_turns`, `auditor_escalate_max_turns` | 40, 80 | base of an auditor session, and of the Opus rerun; 0 = no cap |
| `reviewer_max_turns` | 40 | base of a reviewer session; 0 = no cap |
| `examiner_max_turns`, `probe_max_turns` | 80, 80 | base of an examiner and a probe session; 0 = no cap |
| `turn_cap_lines`, `turn_cap_step` | 1000, 5 | changed lines per step, 0 = the cap never grows; turns per step |
| `turn_cap_max` | 100 | no cap is above this |

The defaults come from 2750 stored sessions, up to 2026-12-30. `claude --max-turns` counts the answers of the model, so these were counted in the transcripts; the `turns` field of `metrics.jsonl` also counts tool results and is two to four times larger. A first arch audit took at most 31 turns below 3000 changed lines, and at most 38 above; the median rose from about 13 to about 30. With 5 turns per 1000 lines the warning at 3000 lines comes at turn 41, after the longest of them. Reviews took 12 turns in the median, and 2 of 2362 took more than 40. The examiner and the probe have no stored session yet: they get the base of the auditors' rerun, because they run six or more scenarios and their reply is the only result.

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
