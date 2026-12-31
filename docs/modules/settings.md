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
Names and defaults: `configuration/entry_flow.py`. Each switch set to false gives the flow without that step. They act only in a feature that has entries, `fix_class_check` and `fix_cover_check` everywhere. With `request_entries` on, every feature planned by `cs-plan run` has them.

| Setting | Default | Effect |
|---|---|---|
| `entry_briefs` | true | entry line and card in the dev, reviewer, audit and fix-plan briefs |
| `request_entries` | true | `cs-plan run` writes the entries file of a feature that has none: the backlog lines of its request, else one entry for the whole request; false = such a feature has no entries, so no entry text in its briefs and no examiner |
| `request_rest_min_chars` | 60 | a request that lists entries gets one more entry for its other text when that text has this many characters |
| `entry_probe` | false | a probe writes each entry's card before the plan; `probe_model`, `probe_max_turns`; off until a real run shows that it helps |
| `entry_examiner` | true | one examiner per entry in the last phase; `examiner_model`, `examiner_max_turns` |
| `examiner_unchecked_blocks` | false | a scenario an examiner could not run asks the lead; false shows it and goes on |
| `examiner_unexamined_stays` | true | an entry of which an examiner could run nothing stays in the backlog, blocked, when the loop lands it; false closes it like any other |
| `entry_pairs_examiner` | false | one more examiner for how the entries meet; not measured yet |
| `entry_session` | false | a dev goes on in the session of the same entry; `entry_session_max_context`; the plan check then warns of side-by-side tasks (`entry-split:`); not measured yet |
| `off_entry_security_blocks` | true | a critical or high security finding outside the entries asks for a fix; false files it to the backlog |
| `fix_cover_check` | true | each audit that said FIXES is named by a fix task (`Answers:`); a plan that leaves one out is written again, unless a task drops it with a reason (`Dropped:`) |
| `fix_class_check` | false | a fix task names its fault class and covers the other sites; off because its header check stopped runs and caught nothing |

### Turn caps

A session that checks work ends at a turn cap, never at a sum of money, because the same sum buys different work on each model. Code: `turn_caps.py`.

The cap is the base of the role plus `turn_cap_step` turns per full `turn_cap_lines` changed lines, at most `turn_cap_max`. When the maximum cuts a base, the driver says so on stderr. The Opus rerun of a sec or arch audit always gets at least one step more than the first pass, so the first pass stays one step below the maximum. Git counts the lines (added and deleted) of the stage range for an auditor or examiner, and of the job branch for a reviewer. Generated files are left out ([review_size.py](../../agent-pipeline/tools/pipeline/review_size.py)): those that `.gitattributes` marks with `-diff` or `linguist-generated`, those whose header has the `generated_marker`, and those under a `regenerate_after_merge` path. A lock file that none of these marks still counts. Without a diff to measure (a probe) the base stays.

The system prompt names the cap. From three quarters of it a hook (`turn_warning.py`, passed with `--settings`) tells the session after the tool calls of each turn, refused calls too, to write its report. Both are options of the claude command: a run on another provider gets neither, because the `max_turns` of its route bounds it.

Work that the cap stopped never counts as passed ([unfinished.py](../../agent-pipeline/tools/pipeline/unfinished.py)). A report names it in the `unchecked` list of its status block, the only place a script reads, and when the session reached the warning or was cut, the script turns CLEAN or PASS into ESCALATE for a reviewer and for a first sec or arch pass, and into BLOCKED for each other audit. A list of the wrong shape, or a single status block that cannot be read, counts as work left. Below the warning the list stands in the report event as information and changes no verdict. The driver decides this, never the text: it counts the answers in the session's transcript as the hook does (the `turns` of claude's result count tool results) and writes a `turn_limit` event before the report is recorded. A session with a cap whose answers cannot be counted counts as one that reached it; a run on another provider has no such cap, so its list is always information. The examiner has the list inside its `examination`. A first sec or arch pass that is cut with no report goes to the Opus rerun. A reviewer that twice leaves no report goes to the lead, not to the dev.

| Setting | Default | Effect |
|---|---|---|
| `auditor_max_turns`, `auditor_escalate_max_turns` | 40, 80 | base of an auditor session, and of the Opus rerun; 0 = no cap |
| `reviewer_max_turns` | 40 | base of a reviewer session; 0 = no cap |
| `examiner_max_turns`, `probe_max_turns` | 80, 80 | base of an examiner and a probe session; 0 = no cap |
| `turn_cap_lines`, `turn_cap_step` | 1000, 5 | changed lines per step, 0 = the cap never grows; turns per step |
| `turn_cap_max` | 100 | no cap is above this; 0 = no maximum |

Each of these is a whole number of 0 or more; any other value stops the run with an error that names the setting.

The defaults come from 2750 stored sessions, up to 2026-12-30. `claude --max-turns` counts the answers of the model, so these were counted in the transcripts; the `turns` field of `metrics.jsonl` also counts tool results and is two to four times larger. A first arch audit took at most 31 turns below 3000 changed lines, and at most 38 above; the median rose from about 13 to about 30. With 5 turns per 1000 lines the warning at 3000 lines comes at turn 41, after the longest of them. Reviews took 12 turns in the median, and 2 of 2362 took more than 40. The examiner and the probe have no stored session yet: they get the base of the auditors' rerun, because they run six or more scenarios and their reply is the only result.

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

### Test commands
| Setting | Default | Effect |
|---|---|---|
| `affected_test_cmd` | none | Runs named test files; `{files}` is replaced by their paths. One command string, or a map of file pattern to command: the first pattern that matches wins, and `*` also matches `/`. A `bash -c` command takes no files and counts as none |
| `affected_test_empty_exits` | `[]` | List of exit codes of these commands that mean "nothing to run" (pytest: 5). Not red |
| `changed_tests_max` | 20 | The most changed test files one task runs |

Example for two languages: `{"*.py": "pytest {files}", "web/*.test.ts": "npx vitest run {files}"}`.

A test file never makes a task red when no command takes it, it is over the limit, its command found nothing to run or the program of its command is not installed: the reviewer brief lists it with the reason. So are the files of a command without `{files}`: the command runs, but nothing shows that it ran them. A real failure is red. So is exit 127 or a "not found" text of a program that did start: the tests themselves can give it.

A changed file that a Test line runs in full is not run again. A Test line that names a node id (`file::test`) or picks tests by name (`-k`, `--deselect`) runs only some of them: the project's command then runs the whole file, unless it already passed on the identical tree, and the reviewer brief lists the file only when no command can. Any other option (`-m browser`, `-x`, `-n 4`) is trusted: no second run and no note. With `testrun` set to false, the related-tests check runs the changed files.

One command string on a project with two languages gets one call per file extension. A runner that rejects the other type then makes the task red, and the message names the map; a runner that ignores a type and exits 0 passes it unseen. Use the map there.

### Checks of a project

All are off until the project names its own commands.

| Setting | Default | Effect |
|---|---|---|
| `docs_links_cmd` | none | the links check the final-docs brief names |
| `dev_gate_full_cmds` | `[]` | the project's full gate commands: the dev brief says never to run them, and `dev_gate_audit` warns when a dev did |
| `gate_flake_rerun` | true | a red command of a task gate, a merge gate or the final test runs once more, unchanged; green then is a flake, named in the report |
| `final_gates` | `local` | who judges `gates_final`: `local` = they run on this host; `ci` = the project's CI, read at the end of each phase and at `pr-ready`; no CI result = they run on this host |
| `checks_required` | `[]` | names of CI workflows or check runs that must all succeed before CI counts as green; one with no run yet is waited for, then blocks by name; no name may also be in `checks_optional` |
| `test_ban` | `[]` | list of `{"pattern", "use"}`: a `Test:` command that matches is a plan error (`testban:`) that names `use` |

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
