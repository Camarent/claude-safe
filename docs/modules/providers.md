---
paths: [.claude/tools/pipeline/providers.py, .claude/tools/pipeline/provider_vibe.py, .claude/tools/pipeline/vibe_prompt.py, .claude/tools/pipeline/vibe_guard.py, .claude/tools/pipeline/vibe_confine.py, .claude/tools/pipeline/configuration/literals.py]
summary: provider routing per role: the claude and Mistral Vibe providers, the route table, the usage-limit and clean-failure fallback, the vibe confinement, and the runbook
---
# providers

## Purpose
A session of a pipeline role runs on one provider. The default provider is claude. A role with a route row runs on Mistral Vibe when that provider is enabled. A usage limit or a clean vibe failure reruns the same role on the fallback provider. Nothing else changes for the claude path.

## Public surface
- Settings: every name below is a tool setting of `configuration/literals.py` (`_SETTINGS`). The env override is `CS_<NAME>` where the setting allows it. The pipeline.json key is the lowercase name, read under `tool_settings`.
  - `PROVIDERS`: enabled providers, default `claude,vibe`; read only by the routed session. Env `CS_PROVIDERS` is a comma list, e.g. `claude`. A route that names a disabled provider runs on the claude row.
  - `PROVIDER_ROUTES`: the route table (see below). No env override.
  - `PROVIDER_FALLBACK`: pairs (provider, provider to rerun on). Default `((vibe, claude), (claude, vibe))`: a Claude usage limit reruns the routed role on Mistral instead of waiting. No env override.
  - `PROVIDER_PRICES`: USD per 1M tokens per route model (input, cached, output). Default prices the route model `mistral-large-4-0`. A model without a row is not priced.
  - `VIBE_CMD`: the vibe command, default `vibe`, split on spaces.
  - `VIBE_RETRIES`: default `2`. Retries after a transient failure (HTTP 429, 5xx, a network drop).
  - `VIBE_BACKOFF_S`: default `5`. Seconds between retries.
  - `VIBE_MAX_PARALLEL`: default `2`. Vibe runs at once.
  - `VIBE_MAX_DENIALS`: default `5`. Refused tool calls after which the run stops with a `vibe blocked` answer and reruns on claude; `0` never stops.
  - `VIBE_TOOL_MAP`: Claude tool name to Vibe tool name. Default `Read->read_file, Edit->edit, Write->write_file, Bash->bash, Grep->grep`. Tools not in the map are dropped.
- Route table `PROVIDER_ROUTES`: one row per (role, tier). Columns, in order: role, tier, provider, model, reasoning, max_turns, max_price USD, time_limit s. Tier `None` means not applicable. Default rows: `dev` tier 2 (Sonnet dev), `final-docs`, `plan-reviewer`, `fix-plan`, `plan-fix` (architect fix rounds, the fix-plan row). Each default row runs on `vibe` with `mistral-large-4-0`. A Haiku dev is tier 1, which has no row, so it stays on claude.
- `route(role, tier)` (`.claude/tools/pipeline/providers.py:34`) returns the row that applies, or the claude row. `route_of(dispatch)` (`.claude/tools/pipeline/providers.py:45`) maps a dispatch to its (role, tier). Reviewers, auditors and the other architects always keep the claude path.
- Fallback: `fallback_provider` (`.claude/tools/pipeline/providers.py:61`) returns the second name of the provider's `PROVIDER_FALLBACK` row. `fallback_route` (`.claude/tools/pipeline/providers.py:70`) returns the route row the role reruns on, only when that provider is enabled and has a row for the role at the tier. Otherwise the rerun is on the claude row.
- Vibe run: `run` (`.claude/tools/pipeline/provider_vibe.py:255`) starts the vibe command headless with the route limits, the mapped tools and the add-dirs of `vibe_guard`. It reduces the result to the `claude.usage` shape plus `provider`, `model`, `lp_calls` and `clean_failure`. `lp_calls` counts the `lp nav` and `lp find` calls the run made.
- Vibe prompt: `session_inputs` (`vibe_prompt.py:65`) turns the claude session args into the vibe run's inputs: the agent file's role rules, the guideline pointers, the stop rule and the task text as the prompt; the agent file's frontmatter tools as the tool list; and the project `.work` dir plus the `.notes` dir next to it as the extra read-only dirs (the practices folder is the other one). A run that ends without a final answer (turn cap or empty reply) is a clean failure, so the role reruns on claude.
- Confinement: `confine` (`.claude/tools/pipeline/vibe_guard.py:134`) writes the job config under the job scratch dir, never under the user's vibe home. The config denies access outside the job worktree and drops the project context. The `pre_tool` hook written by `confine` (`_hooks_text`, `.claude/tools/pipeline/vibe_guard.py:101`) is the pre-tool verdict. `add_dirs` (`.claude/tools/pipeline/vibe_guard.py:70`) passes the practices folder read-only.
- Hooks and the feedback loop: `confine` writes a private Vibe home per session (config.toml for settings, hooks.toml for hooks: Vibe reads hooks only from hooks.toml, with name, type and command). The strict `pre_tool` guard refuses git push, a commit outside `wt.py commit`, an unwrapped test run, a shell write outside the worktree and a recursive search over a directory (`grep -r DIR`, `ls -R`), each with a reason that names the way out. A recursive `grep` whose every operand is a plain file is not refused: the hook rewrites it without the recursive option (`grep -rn x f.md` becomes `grep -n x f.md`, the same reads), because Vibe would ask an approval for the flag that a headless run cannot give. A `notification` hook logs an approval request that a headless run cannot answer. Every refusal is counted, and once `VIBE_MAX_DENIALS` calls were refused a `pre_llm` hook ends the run with an answer that starts `vibe blocked`; the adapter reads that as a clean failure and the role reruns on claude. The Claude tool names map to Vibe's through the `VIBE_TOOL_MAP` setting (`read_file`, `edit`, `write_file`, `grep`, `bash`): a wrong name enables no tool, and Vibe reports it as a denial.
- Command rewrites (`vibe_confine` module, `rewrite_command`): the pre-tool hook rewrites a bash command before it refuses. Three rewrites, each keeps the same reads:
  - Recursive grep flag drop: `_rewrite_segment` drops the recursive letters of a `grep` whose operands are all plain files under the worktree (`_without_recursion`). A recursive search over a directory is still refused by `_recursive_reason`.
  - Leading cd strip: a `cd TARGET` segment that names the worktree, followed by a `CD_JOINERS` operator (`&&` or `;`), is dropped (`CD_SEGMENT_RE`, `_cd_to_cwd`). A cd to any other place is kept.
  - Absolute-path relativize: an absolute operand that resolves under the worktree is rewritten to its worktree-relative form (`_relative_operand`, `_relative_forms`). The check uses the real path, so a symlink out of the worktree is not rewritten.
  - The hook accepts a rewrite only when `_same_words` confirms the new words match the old ones with those edits applied. Otherwise the command stays as it was.
  - Outcome for `cs-plan check`: no guard layer refuses it. The hook allows the call, and `vibe_confine` has no rewrite for it. A failure seen in a replay came from `cs-plan` itself: `--stage` resolves under `--dir`, which defaults to the worktree, and the stage's `TASKS.md` lives in the main checkout. The fix belongs in the `cs-plan` caller, not in the guard. Do not widen the write or read reach of the guard to fix it. The regression test `test_cs_plan_check_allowed` in the vibe guard tests keeps the guard from refusing it. The replay is recorded in the research note on Mistral refusals.
- Diff check: `diff_check` (`.claude/tools/pipeline/vibe_guard.py:196`) runs after each vibe run. It lists the violations of the job diff against the allowed paths.

## Runbook
Lines for `.notes/run-with-wrapper.md`, which the lead copies (`.notes/` is git-ignored):
- Where Mistral runs: only in the routed session (`routed_session.session`, which holds the router and the vibe adapter). The entry scripts `wave.py` and `plan.py`, the composition root, pass it to `main` as `session`; it travels on the run (`Run.session`) to the driver, the plan run and the feature flow, which call `claude.session_of(run)`. A command built without it, a test for example, gets `claude.session`, which starts the claude command only and has no vibe code, so no test can start a real model call on Mistral. `CS_PROVIDERS=claude` turns Mistral off in a real run.
- A driver wait on a usage limit becomes a rerun on `PROVIDER_FALLBACK` when vibe is enabled. It does not wait for the reset in that case. Otherwise the wait sleeps in slices and can end early: `limit_probe` (`.claude/tools/pipeline/claude.py:499`) runs one short tool-less claude call after each slice (the `LIMIT_PROBE_PROMPT` and `LIMIT_PROBE_TIMEOUT_S` settings) and a clean answer reruns the session. A clean vibe failure reruns on claude with `failed_provider` set on the result, which the driver logs as one `provider_fallback` event.
- Retro line: `provider fallback ran: <n> sessions, roles <roles>`. It comes from `feature_retro.fallback_lines`, which counts the sessions that reran.
- Reading `lp_calls`: each session line in the metrics carries `lp_calls` only when the run made `lp` calls. The aggregate reads `lp_calls` per provider from the digest, so compare vibe and claude sessions there.

## Invariants and gotchas
- The claude path is unchanged when `PROVIDERS` is `claude`. No vibe code runs.
- A clean vibe failure reruns on the fallback provider the same way a usage limit does.
- Confinement: a vibe session never writes outside its job worktree and scratch dir. The job diff is checked after the run.
- The API key is never read, passed or logged by the adapter. vibe reads it from its own environment.

## Depends on / used by
- Depends on: the vibe command, the tool settings of `configuration/literals.py`.
- Used by: the dev dispatch of the driver ([driver.py](../../.claude/tools/pipeline/driver.py), `route_of`), the E1 route ([e1.py](../../.claude/tools/pipeline/e1.py), `route`, `claude_row`), the usage-limit loop of the claude run ([claude.py](../../.claude/tools/pipeline/claude.py), `fallback_route`), the metrics session lines (`lp_calls`), and the retro fallback line. The rules for adding a role are in [providers practice](../../.claude/practices/providers.md).
