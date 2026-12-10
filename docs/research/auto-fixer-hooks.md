# auto-fixer hooks: where the fixer plugs into the pipeline

Research for the auto-fixer stage. Each answer names the repo path and the symbol. Facts from code read at this commit; the fixer hook itself is not yet wired (see (d)).

## (a) Headless agent session: start and token/cost figures

- Start: `.claude/tools/pipeline/session.py`, function `session` calls `_claude_session`, which calls `claude.run_claude` (`.claude/tools/pipeline/claude.py`).
- `run_claude` runs `claude -p` through `subprocess.Popen` in its own session group, with args built by `claude_args` (`--agent`, `--model`, `--effort`, `--max-turns`, `--output-format` json). It tracks the process (`track`) and records its group id (`pgid_record`) so a stopped driver can kill it (`kill_group`, `kill_all`).
- Result: `_session_result` parses the claude JSON. On any failure `run_claude` returns `is_error: True` and never raises.
- Figures: `claude.usage(res, guards, turn_cap)` maps the JSON to `turns`, `input`, `output`, `cache_read`, `cache_write`, `cost_usd` (from `total_cost_usd`), `seconds`, `seconds_api`, `error`, `stopped`, `denials`, `sid`, `tools`, `search`, `cap_hit`.
- Usage-limit waits: `_claude_session` loops on `claude.limit_wait`, so a session can wait out a usage limit before it returns.
- Price fallback: `.claude/tools/pipeline/prices.py`, functions `lookup` and `cost`.

## (b) Metrics row shape and its writer

- File: `metrics.jsonl` in the stage or feature dir (`METRICS_LOG`).
- Session row: `metrics.session_line(c, session_id, agent, model, u, verdict, task, reason)` writes `{"ev": "session", "ts", "stage", "wave", "id", "task", "agent", "model", "provider", <SUMS fields>, "sid", "verdict", "error"}`, plus optional fields from `_add_optional`, `_add_session_fields` and `_add_vibe_fields`. It adds `cost_usd` to the run cost and appends with `util.append_jsonl`.
- Free-form event row: `metrics.event(c, name, **fields)` writes `{"ev": NAME, "ts", "stage", ...}`. Readers that filter `ev == "session"` skip it.
- Wave and total rows: `metrics.wave_line`, `metrics.total_line`. Aggregates: `metrics.aggregate`, `metrics.session_totals`.
- Fixer event name: `configuration/layout.py`, constant `EV_FIXER_RUN = "fixer_run"`. A fixer run is written through `metrics.event` with this name (planned, not yet called).

## (c) Feature retro: lead cost lines and the fixer line

- Entry: `.claude/tools/retro/feature_retro.py`, function `main`. It builds the digest with `render` and appends:
  - `lead_cost.feature_lines` as the section `## Lead cost of the whole feature (script, USD from prices.py)`.
  - `cost_lines` (per lead transcript, `lead-session` and `lead-spawned`) as `## Lead cost (estimate)`.
- Per-line format: `_cost_line(label, c)`.
- Per-stage lead lines: `retro/retro_numbers.py` calls `lead_cost.lead_lines`.
- Ask section: `_ask_lines` renders `## ask_main stops (N, per phase: ...)` from `ask_causes`.
- Where a fixer line fits: a `## Fixer runs` section in `render`, next to `_ask_lines`, fed from the `fixer_run` events in `metrics.jsonl` (count, status, cost via `_cost_line`). Not yet written.

## (d) Open asks, report paths, and exit 4

- Ask log: the orch event log `orch.jsonl` (`ORCH_LOG` in `configuration/layout.py`). `cli_orch.cmd_next` writes an `{"ev": "ask", "message": ...}` event through `_log_ask`, skipping a repeat of the last ask. An unreported dispatch becomes an ask too (`util.unreported`).
- Ask text: `cli_wave_ask._ask_entries` groups repeats; `_ask_text` prints each ask with its cause and command. A report path is found with `ASK_PATH_RE` (`\S+\.md\b`); `feature_retro.ASK_PATH_RE` does the same.
- Blocked state: `entry.write_blocked(stage_dir, msg)` writes `BLOCKED.md` in the stage dir and, for a phase dir, a copy in the feature folder. `entry.blocked_line` prints it. `entry.clear_blocked` removes it.
- Exit code: `configuration/layout.py`: `EXIT_OK = 0`, `EXIT_LIMIT = 3`, `EXIT_BLOCKED = 4`. `cli_wave._blocked` returns `EXIT_BLOCKED` after writing the block (`EXIT_LIMIT` for max-waves). `cli_feature._feature` returns `EXIT_BLOCKED` on a dirty tree, red base, or a lock held.
- Wrapper: `scripts/pipeline_auto.py` does not read the exit code. `main` checks the argv and then `os.execve`s `cs-wave`, so the exit code comes straight from the driver. Telling 4 from 3 and 0 is therefore the caller's job; no code does it yet.
- Fixer config: `configuration/defaults.py`, `FIXER_ENABLED_DEFAULT` and the `fixer` setting (`enabled`, `max_runs`).

## (e) Agent registration

- Agent files: `.claude/agents/<stem>.md` (`fixer.md` is present).
- Size caps: `.claude/tools/tests/agent_caps/<stem>.cap`; `fixer.cap` is present. The first non-comment line is the byte cap; `#` lines keep its history.
- Cap test: `.claude/tools/tests/test_agent_rules.py`, function `agent_caps` reads `CAP_DIR`.
- Other agent-file checks: `test_agent_files.py`, `test_agent_frontmatter.py`, `test_agent_model_tables.py`, `test_agent_fixer.py`.
- Runtime lookup: `pipeline/requests.py` imports `agent_types` from `pipeline/agents.py`; `metrics.session_line` takes the default model from it.
- Verdict word: `configuration/verdicts.py`, constant `FIXER = "fixer"`.

## Open points

- The pause hook (start a fixer on open asks, relaunch the driver, stop on a repeat) is not in code yet. Only config, the agent file and `fixer_report.py` (`parse_header`, `add_later_line`) exist.
- `scripts/pipeline_auto.py` has no exit-4 branch.
