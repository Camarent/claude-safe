# internal settings

The setting names the code reads, with their defaults, and the files of one PC. A project owner needs [settings](settings.md) only: each name here is set by a key of `pipeline.json` or by the pipeline. In `pipeline.json` itself every name here is an error; only `pipeline.local.json` and `PIPELINE_OVERRIDES` hold them, for a measured trial on one PC and for the tests.

[project_file.py](../../agent-pipeline/tools/pipeline/configuration/project_file.py) translates the keys of `pipeline.json` to these names. `project()` does it for each source below; a tool that reads `pipeline.json` itself reads it with `read_internal`.

## Project settings: override order

`project()` builds one config dict. Later sources win, key by key, and name by name inside `tool_settings`:

1. Defaults: `PROJECT_DEFAULTS`, and for the repo that holds the pipeline itself `pipeline_repo_settings` (its launcher, install check and install sync, and its `instruction_files`).
2. Project file: `pipeline.json` in the workspace, with the keys of [settings](settings.md) only.
3. Machine-local project file: `pipeline.local.json` in the workspace (git-ignored; `LOCAL_CONFIG_FILE`).
4. Override env variable: `PIPELINE_OVERRIDES` (`ENV_OVERRIDES`), a JSON object read from the environment.

A missing file or an unset variable adds nothing. A broken JSON file or a non-object raises `ConfigError` and names its source. Sources 3 and 4 hold the names of this page and may hold the keys of `pipeline.json` too; an unknown name in them is an error that gives the nearest name. A name that is gone (`configuration/removed.py`) is left out, and one line on stderr names it.

### Entry settings
Names and defaults: `configuration/entry_flow.py`. They act only in a feature that has entries; every feature planned by `cs-plan run` has them. No step of that flow has a switch.

| Setting | Default | Effect |
|---|---|---|
| `request_rest_min_chars` | 60 | a request that lists entries gets one more entry for its other text when that text has this many characters |

### Examiner sessions

Names and values: `configuration/exam_batches.py`; constants of the pipeline, no project setting.

| Constant | Value | Effect |
|---|---|---|
| `EXAM_BUDGET_TOKENS` | 120000 | the context an examiner session is expected to end with; looks are added below it |
| `EXAM_START_TOKENS` | 13000 | context before the first answer |
| `EXAM_READING_TOKENS` | 30000 | context a look adds beside its pack |
| `CHARS_PER_TOKEN` | 2.2 | characters of a tool result per token |
| `EXAM_PACK_MAX_CHARS` | 45000 | characters of one pack without its list of what was left out; one Read call takes it whole, and two fit one session |
| `EXAM_FUNCTION_MAX_LINES`, `EXAM_FUNCTION_WINDOW` | 80, 12 | a longer changed function is shown in windows of 12 lines on each side of a changed line |
| `EXAM_CALLERS_MAX`, `EXAM_CALLER_CONTEXT` | 4, 1 | callers shown per changed function, and the lines on each side of a call |
| `EXAM_ALONE_AFTER` | 2 | sessions without a report on an entry, after which it runs alone |

Source: 18 stored examiner sessions up to 2027-01-01, one entry each. Measured: the start (12,800 to 13,700), and 2.0 to 2.35 characters per token, from the growth of the context less the output. In the ten first looks at one backlog entry, answers and run output took 18,000 tokens in the mean, and code they opened 42,000. A pack replaces most of that reading; that 12,000 are left is assumed, not measured. Check it on the first sessions with packs: `cs-numbers` prints the context at their end and the files they opened.

### Small stages

`small_batch_audit_max_tasks` (5) and `small_audit_max_lines` (600), both in `configuration/audit.py`; `pipeline.local.json` may set them, `pipeline.json` never. A stage within both in its first audit round has one combined audit; a task limit of 0 turns that off. Each limit is a whole number of 0 or more; any other value stops the load with an error that names the setting.

| Setting | Default | Effect |
|---|---|---|
| `audit_documents` | `["*.md"]` | files whose lines do not count, nor the tasks whose stored patches change only them; `*` also matches `/` |
| `audit_instruction_files` | `[]` | set by `instruction_files` of `pipeline.json` ([how an entry matches](settings.md)): files that count as code although `audit_documents` names them. For the repo of the pipeline `pipeline_repo_settings` names `agent-pipeline/`, `CLAUDE.md` and `AUDIT.md` |

Generated files count as code here, unlike for the turn caps. The lines are those of every repo that holds the stage branch. What cannot be counted makes the stage not small, and `why` of the `audit_shape` event names it: a range git cannot read, a binary file, a tracked nested repo whose commit moved and which has no stage branch, a repo where the stored patches of the tasks change code and the range shows none (only a range without any line of code is seen: one that holds a part of the change contradicts nothing). Such a stage always has a security audit.

Every repo but the audited one is measured from its release branch, because a phase records its start for the audited repo only. So once the stage branch of another repo holds more than 600 lines, every later phase with audits is not small and may get the second auditor. A change of the file mode counts 0 lines, and a line counts as one however long it is.

Source: the stored patches of the first audit round of 125 audited stages of this repo and 140 of a second project, without documents. Plain stages and middle phases with 1 to 5 tasks have a median of 260 and 334 lines; 5 of 42 and 9 of 39 are over 600. A finish phase counts the tasks and the lines of all phases: 15 of 16 and 19 of 19 are over both limits.

### Turn caps

A session that checks work ends at a turn cap, never at a sum of money, because the same sum buys different work on each model. Code: `turn_caps.py`.

The cap is the base of the role plus `turn_cap_step` turns per full `turn_cap_lines` changed lines, at most `turn_cap_max`. When the maximum cuts a base, the driver says so on stderr. The Opus rerun of a sec or arch audit always gets at least one step more than the first pass, so the first pass stays one step below the maximum. Git counts the lines (added and deleted) of the stage range for an auditor or examiner, and of the job branch for a reviewer. Generated files are left out ([review_size.py](../../agent-pipeline/tools/pipeline/review_size.py)): those that `.gitattributes` marks with `-diff` or `linguist-generated`, and those whose header has the `generated_marker`. A lock file that none of these marks still counts. Without a diff to measure the base stays.

The system prompt names the cap. From three quarters of it a hook (`turn_warning.py`, passed with `--settings`) tells the session after the tool calls of each turn, refused calls too, to write its report. Both are options of the claude command: a run on another provider gets neither, because the `max_turns` of its route bounds it.

Work that the cap stopped never counts as passed ([unfinished.py](../../agent-pipeline/tools/pipeline/unfinished.py)). A report names it in the `unchecked` list of its status block, the only place a script reads, and when the session reached the warning or was cut, the script turns CLEAN or PASS into ESCALATE for a reviewer and for a first sec or arch pass, and into BLOCKED for each other audit. A list of the wrong shape, or a single status block that cannot be read, counts as work left. Below the warning the list stands in the report event as information and changes no verdict. The driver decides this, never the text: it counts the answers in the session's transcript as the hook does (the `turns` of claude's result count tool results) and writes a `turn_limit` event before the report is recorded. A session with a cap whose answers cannot be counted counts as one that reached it; a run on another provider has no such cap, so its list is always information. The examiner has the list inside its `examination`. A first sec or arch pass that is cut with no report goes to the Opus rerun. A reviewer that twice leaves no report goes to the lead, not to the dev.

| Setting | Default | Effect |
|---|---|---|
| `auditor_max_turns`, `auditor_escalate_max_turns` | 40, 80 | base of an auditor session, and of the Opus rerun; 0 = no cap |
| `reviewer_max_turns` | 40 | base of a reviewer session; 0 = no cap |
| `examiner_max_turns` | 80 | base of an examiner session with one entry; each further one adds `EXAM_LOOK_TURNS` (40), also above `turn_cap_max`; 0 = no cap |
| `turn_cap_lines`, `turn_cap_step` | 1000, 5 | changed lines per step, 0 = the cap never grows; turns per step |
| `turn_cap_max` | 100 | no cap is above this; 0 = no maximum |

The pipeline sets them all. Each is a whole number of 0 or more; any other value in `pipeline.local.json` stops the run with an error that names the setting.

The defaults come from 2750 stored sessions, up to 2026-12-30. `claude --max-turns` counts the answers of the model, so these were counted in the transcripts; the `turns` field of `metrics.jsonl` also counts tool results and is two to four times larger. A first arch audit took at most 31 turns below 3000 changed lines, and at most 38 above; the median rose from about 13 to about 30. With 5 turns per 1000 lines the warning at 3000 lines comes at turn 41, after the longest of them. Reviews took 12 turns in the median, and 2 of 2362 took more than 40. The examiner gets the base of the auditors' rerun, because it runs six or more scenarios; 13 stored sessions at one backlog entry took 10 to 23 answers.

### Host and plan constants

| Setting | Default | Effect |
|---|---|---|
| `lang_allow` | Go: `go`, `gofmt`, `golangci-lint` | Bash commands a session may run besides the allowlist, per language found in the repo root (`LANG_MARKERS`; Go: `go.mod` or `go.work`); a value must be a list of patterns, any other value allows nothing and is logged; `{}` = none. A project adds its own commands in `tools` |
| `plan_gap_fix` | true | gaps left after the fix round of a plan review get one more step for just these gaps; false = the plan ends with them |
| `worktrees` | in a git repo | each task works in a checkout of its own; false = all tasks in the main checkout, one after the other |
| `github_hosts` | `github.com` | hosts of `origin` on which the PR flow runs: add the host of a GitHub Enterprise server |

### Planner constants
`configuration/plan_tool.py` holds them; none has a project key.

| Constant | Value | Effect |
|---|---|---|
| `REFUSAL_RULES`, `KIND_RULES` | texts | the rule and an accepted form per refusal and per kind of check error |
| `PLAN_PACK_MAX_CHARS`, `PLAN_PACK_LOOKUP_S` | 40000, 120 | size of a planner's pack, and the seconds its code lookups may take |
| `TASKS_PER_ENTRY` | 2.4 | size estimate from backlog entries: median of 9 batches, 1 to 14 |
| `TASKS_PER_NAMED_FILE` | 1.5 | size estimate from the files a request names: median of 215 features, with a wide spread |
| `TASK_FILES_HINT`, `TASK_LINES_HINT` | 3, 150 | size hint for a task. Over 1068 and 493 stored tasks Haiku passed first in 61 % below 50 changed lines and 31 % from 150 to 399, and in 59 % with one predicted file, 44 % with 2 or 3 and 38 % with 4 to 6 |

### Limits of a slow or fast project

All are keys of `tool_settings`, which holds only these, `ci_path` and `providers`; env `CS_<NAME>` wins (for example `CS_SLOW_PASS_WARN_S`). `LIMIT_SETTINGS` lists them: `limit_env` carries them into a folder with no `pipeline.json`, such as a job worktree. A time-out text names the setting and its value.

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
| `changed_tests_max` | 20 | The most changed test files one task runs. Set by the pipeline |

An exit code of such a command that means "nothing to run" is not red. The pipeline knows it per kind of test file (`EMPTY_RUN_EXITS` in `planning_affected.py`; `.py`: 5, the code of pytest). The plan run of the Test lines refuses a line that ends with it, and a red test run with it is a fault of the Test line.

Example for two languages: `{"*.py": "pytest {files}", "web/*.test.ts": "npx vitest run {files}"}`.

A test file never makes a task red when no command takes it, it is over the limit, its command found nothing to run or the program of its command is not installed: the reviewer brief lists it with the reason. So are the files of a command without `{files}`: the command runs, but nothing shows that it ran them. A real failure is red. So is exit 127 or a "not found" text of a program that did start: the tests themselves can give it.

A changed file that a Test line runs in full is not run again. A Test line that names a node id (`file::test`) or picks tests by name (`-k`, `--deselect`) runs only some of them: the project's command then runs the whole file, unless it already passed on the identical tree, and the reviewer brief lists the file only when no command can. Any other option (`-m browser`, `-x`, `-n 4`) is trusted: no second run and no note. 
One command string on a project with two languages gets one call per file extension. A runner that rejects the other type then makes the task red, and the message names the map; a runner that ignores a type and exits 0 passes it unseen. Use the map there.

### Checks of a project

All are off until the project names its own commands. The commands of `checks` are the ones only the driver runs (`driver_commands`): the dev brief says never to run them, and `dev_gate_audit` warns when a dev did.

| Setting | Default | Effect |
|---|---|---|
| `docs_links_cmd` | none | the links check the final-docs brief names: the command of the check named `links` |
| `gate_flake_rerun` | true | a red command of a task gate, a merge gate or the final test runs once more, unchanged; green then is a flake, named in the report. Set by the pipeline |
| `final_gates` | `local` | who judges `gates_final`: `local` = they run on this host; `ci` = the project's CI, read at the end of each phase and at `pr-ready`; no CI result = they run on this host |
| `webtest_tools_available` | true | false = `ui.own_browser_tests`: the project's own checks test the UI in a browser. `final-webtest` is then a script step that records `UNVERIFIED-WEB: skipped`, also on a host with a browser |
| `checks_required` | `[]` | names of CI workflows or check runs that must all succeed before CI counts as green; one with no run yet is waited for, then blocks by name; no name may also be in `checks_optional` |

### `early_plan`

Plans the next phase while the current one runs ([flow](flow.md), section 1). Off for every project (`EARLY_PLAN_SETTING` in `PROJECT_DEFAULTS`). For a trial on one PC set `"early_plan": true` in `pipeline.local.json`.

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
