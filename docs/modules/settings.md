# settings

Two kinds of settings feed the pipeline: project settings (the `project()` reader of the configuration package) and per-PC local files (kept out of the repo).

## Project settings: override order

`project()` builds one config dict. Later sources win, key by key:

1. Defaults: `PROJECT_DEFAULTS`.
2. Shared project file: `pipeline.json` in the workspace (tracked in git).
3. Machine-local project file: `pipeline.local.json` in the workspace (git-ignored; `LOCAL_CONFIG_FILE`).
4. Override env variable: `PIPELINE_OVERRIDES` (`ENV_OVERRIDES`), a JSON object read from the environment.

A missing file or an unset variable adds nothing. A broken JSON file or a non-object raises `ConfigError` and names its source.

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
