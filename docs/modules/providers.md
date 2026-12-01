---
paths: [.claude/tools/pipeline/providers.py, .claude/tools/pipeline/provider_vibe.py, .claude/tools/pipeline/vibe_guard.py, .claude/tools/pipeline/configuration/literals.py]
summary: provider routing per role: the claude and Mistral Vibe providers, the route table, the usage-limit and clean-failure fallback, the vibe confinement, and the runbook
---
# providers

## Purpose
A session of a pipeline role runs on one provider. The default provider is claude. A role with a route row runs on Mistral Vibe when that provider is enabled and the route model is not retired. A usage limit or a clean vibe failure reruns the same role on the fallback provider. Nothing else changes for the claude path.

## Public surface
- Settings: every name below is a tool setting of `configuration/literals.py` (`_SETTINGS`). The env override is `CS_<NAME>` where the setting allows it. The pipeline.json key is the lowercase name, read under `tool_settings`.
  - `PROVIDERS`: enabled providers, default `claude`. Env `CS_PROVIDERS` is a comma list, e.g. `claude,vibe`. A route that names a disabled provider runs on the claude row.
  - `PROVIDER_ROUTES`: the route table (see below). No env override.
  - `PROVIDER_FALLBACK`: pairs (provider, provider to rerun on). Default `((vibe, claude),)`. No env override.
  - `PROVIDER_PRICES`: USD per 1M tokens per route model (input, cached, output). Default prices the route model `mistral-large-4-0`. A model without a row is not priced.
  - `PROVIDER_RETIRED`: static (model, retirement date ISO) pairs. A route to the model on or after that date runs on the claude row. Default empty.
  - `PROVIDER_LIFECYCLE_URL`: the Mistral model lifecycle page, read at wave start by `wave_start_line` when vibe is enabled. Default `https://docs.mistral.ai/getting-started/models`.
  - `VIBE_CMD`: the vibe command, default `vibe`, split on spaces.
  - `VIBE_RETRIES`: default `2`. Retries after a transient failure (HTTP 429, 5xx, a network drop).
  - `VIBE_BACKOFF_S`: default `5`. Seconds between retries.
  - `VIBE_MAX_PARALLEL`: default `2`. Vibe runs at once.
  - `VIBE_TOOL_MAP`: Claude tool name to Vibe tool name. Default `Read->read, Edit->edit, Write->write, Grep->grep, Bash->bash`. Tools not in the map are dropped.
- Route table `PROVIDER_ROUTES`: one row per (role, tier). Columns, in order: role, tier, provider, model, reasoning, max_turns, max_price USD, time_limit s. Tier `None` means not applicable. Default rows: `dev` tier 2 (Sonnet dev), `final-docs`, `plan-reviewer`, `fix-plan`, `plan-fix` (architect fix rounds, the fix-plan row). Each default row runs on `vibe` with `mistral-large-4-0`. A Haiku dev is tier 1, which has no row, so it stays on claude.
- `route(role, tier, today)` (`.claude/tools/pipeline/providers.py:123`) returns the row that applies, or the claude row. `route_of(dispatch)` (`.claude/tools/pipeline/providers.py:134`) maps a dispatch to its (role, tier). Reviewers, auditors and the other architects always keep the claude path.
- Fallback: `fallback_provider` (`.claude/tools/pipeline/providers.py:159`) returns the second name of the provider's `PROVIDER_FALLBACK` row. `fallback_route` (`.claude/tools/pipeline/providers.py:168`) returns the route row the role reruns on, only when that provider is enabled and has a row for the role at the tier. Otherwise the rerun is on the claude row.
- Vibe run: `run` (`.claude/tools/pipeline/provider_vibe.py:163`) starts the vibe command headless with the route limits, the mapped tools and the add-dirs of `vibe_guard`. It reduces the result to the `claude.usage` shape plus `provider`, `model`, `lp_calls` and `clean_failure`. `lp_calls` counts the `lp nav` and `lp find` calls the run made.
- Confinement: `confine` (`.claude/tools/pipeline/vibe_guard.py:145`) writes the job config under the job scratch dir, never under the user's vibe home. The config denies access outside the job worktree and drops the project context. `check` (`.claude/tools/pipeline/vibe_guard.py:289`) is the pre-tool verdict. `add_dirs` (`.claude/tools/pipeline/vibe_guard.py:101`) passes the practices folder read-only.
- Diff check: `diff_check` (`.claude/tools/pipeline/vibe_guard.py:352`) runs after each vibe run. It lists the violations of the job diff against the allowed paths.
- Lifecycle: `lifecycle_report` (`.claude/tools/pipeline/providers.py:98`) lists the model dates of the lifecycle page with whether each route model is still routed. `refresh_lifecycle` (`.claude/tools/pipeline/providers.py:106`) merges the page dates into the table that `route` reads. A page that cannot be read clears them, so `PROVIDER_RETIRED` holds, and the line says the page is unreachable. `wave_start_line` (`.claude/tools/pipeline/providers.py:150`) builds the wave start line from it.

## Runbook
Lines for `.notes/run-with-wrapper.md`, which the lead copies (`.notes/` is git-ignored):
- Turn vibe on: set `CS_PROVIDERS=claude,vibe` for the run. Without it every role stays on claude.
- A driver wait on a usage limit becomes a rerun on `PROVIDER_FALLBACK` when vibe is enabled. It does not wait for the reset in that case.
- Retro line: `provider fallback ran: <n> sessions, roles <roles>`. It comes from `feature_retro.fallback_lines`, which counts the sessions that reran.
- Reading `lp_calls`: each session line in the metrics carries `lp_calls` only when the run made `lp` calls. The aggregate reads `lp_calls` per provider from the digest, so compare vibe and claude sessions there.
- Wave start prints the lifecycle line when vibe is enabled. A retiring model in the line falls back to claude for its roles.

## Invariants and gotchas
- The claude path is unchanged when `PROVIDERS` is `claude`. No vibe code runs.
- A clean vibe failure reruns on the fallback provider the same way a usage limit does.
- Confinement: a vibe session never writes outside its job worktree and scratch dir. The job diff is checked after the run.
- The API key is never read, passed or logged by the adapter. vibe reads it from its own environment.
- A route whose model is retired is never used: `route` falls back to the claude row.

## Depends on / used by
- Depends on: the vibe command, the tool settings of `configuration/literals.py`, the lifecycle page.
- Used by: the dev dispatch of the driver ([driver.py](../../.claude/tools/pipeline/driver.py), `route_of`), the E1 route ([e1.py](../../.claude/tools/pipeline/e1.py), `route`, `claude_row`), the usage-limit loop of the claude run ([claude.py](../../.claude/tools/pipeline/claude.py), `fallback_route`), the wave start line ([cli_wave.py](../../.claude/tools/pipeline/cli_wave.py), `wave_start_line`), the metrics session lines (`lp_calls`), and the retro fallback line. The rules for adding a role are in [providers practice](../../.claude/practices/providers.md).
