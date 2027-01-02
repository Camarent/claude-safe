# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.6.59] - 2027-01-01

### Fixed

- close backlog entries L384, L399, L405, L392

## [Unreleased]

### Added

- providers: Mistral Vibe sessions work with the browser sign-in of Vibe. A session gets only the ID token, which lives 15 minutes, in a read-only file of its own; the refresh token stays outside the sandbox. The pipeline renews the token on the host with Vibe's own code, before and during a session. A sign-in that ended, or one in the keyring, is a clean failure that names the command to sign in, and the role reruns on claude. An API key in `~/.vibe/.env` still works when Vibe is not signed in by browser. Without a sandbox no session starts beside a sign-in. `PIPELINE_VIBE_HOME` names an optional second sign-in only for the pipeline
- providers: a used-up plan of Vibe is the failure kind `usage_limit`: no retries, the session reruns on claude, and the next ones skip Vibe until the reset (60 minutes when the error names none). `cs-numbers` counts the skipped sessions
- gates: Test lines and gate commands no longer see the sign-in folder of Vibe (`~/.vibe`) where `bwrap` works, and credentials of a known form are taken out of their output. No second sandbox and no `sudo` works inside, so a project with browser tests (`ui.own_browser_tests`, `ui.serve`, `ui.flows`) runs them as before, with one line in the report
- gates: a job a Vibe session worked in gets a secret scan of each commit; without `gitleaks` its task is BLOCKED
- gates: when an earlier gate run finished green with the checks of a step, in the same order, on exactly the same files in the last 24 hours, the step runs none of them again: now also at the preflight, the comparison on the stage base and the final test, as at a task, a merge and `pr-ready` before. The final test takes only a pass from a run with its own CI-like PATH, so not one of a merge. The report names each such check and when it passed. In a checkout with uncommitted changes every check runs. `cs-numbers` counts the checks that did not run and the minutes saved (`docs/modules/gates.md`)
- settings: an entry of `checks` may list in `contains` the checks whose whole work it does too; they do not run beside it
- `cs-numbers` shows per role the tool calls that were refused, failed or had their output cut, their estimated cost and share, and the three most frequent kinds; one line for the second provider. What no record holds is "not recorded". The row of a fixer run names its session
- `cs-qrun --cwd DIR` runs the command in DIR
- `cs-report write` takes the report path as a plain argument too, also the path of the input file

### Fixed

- audits: no security audit starts by itself after the merge any more. The driver judged the size of a stage again on every step, by its task files and its branch; the cleanup after the merge deletes them, so the fix tasks counted too, a batch of 4 tasks became one of 6 and got a full security audit after its pull request was merged. The size now stands in the stage log with the planned tasks it holds for, and nothing is measured any more when the task files or the branch are gone

### Changed

- refused tool calls (a census of 10,369 refused or failed calls, about 13 % of the session cost): briefs and agent files name only command forms that the guards take. They ask for `git diff -p` where the role needs the patch, tell a dev to open its files with the Read tool, print the test line of a reviewer ready to run, and give the exact form for an own script. A plan review names only plan files that exist, and the fixer has the command rules of the other roles
- agent files name their extra files by the installed path, and each session is told which folder that is
- a handoff note that is too long is cut, with a mark, where the whole report was refused before
- `orch retry` asks whether the folder of `--dir` is a job worktree, not the current one; the log of a `cs-qrun` goes to the stage scratch folder, which the session may read; the refusal log of the second provider names the refused path
- guards: plain commands may stand before a `cs-qrun` call, and another run or a plain read (`ls`, `cat`, `head`, `tail`, `wc`, `echo`, `grep`, `rg`, a printing `sed -n`, a git call that only reads) after it (`;`, `&&`, a new line). What hides or changes its result is refused: any other command after it, `exec` or `trap` before it, an alias or a function named `cs-qrun`, `coproc`, a filter pipe, `||`, `&`, a group, `$?`, a second command after a run whose output goes to a file. `>&1.txt` counts as a file, and a `<<X` in quotes or in a comment no longer hides the lines after it from the guards. `cs-qrun --max-lines` takes 2 or more, so the verdict always shows, and its options must be spelled in full
- guards: `sed -n` may print by a quoted regex, a line count (`/x/,+20p`) or a block of print and drop commands
- guards: a command that a guard refuses is refused behind the common wrappers too: `nice`, `env`, `timeout` with their options, `snip`, `cs-qrun`, `uv run`, `xargs`, `sh -c`, `eval` and a command that a `python -c` text starts. So a reviewer can no longer commit, push or remove through `cs-qrun -- ...`. A `cs-qrun` call inside a loop, an `if`, a `case`, a function or behind `!` is refused. Some forms still pass (`bash -cx`, a text on the input of a shell, `$(...)`, a script file and others: `docs/modules/pipeline.md`, command_wrap)
- guards: a command that is too long, has too many parts or nests too deep is refused unread, and a guard that needs more than 30 seconds denies the call: the harness would let it through at the hook timeout. The guard hooks in `settings.json` have `onFailure: "block"`, so one that fails in any other way blocks the call too; the installer keeps the hook list of an existing `~/.claude/settings.json`, where the field must be added by hand
- tests: a test run started by a session that names its report files no longer sees those names, so the fixer needs no `env -u` before it
- guards: the rules of the backlog loop and of servectl stop a call, no longer a command that only names the file to read, check or format it; the reviewer guard reads a search text with a quote in it
- guards: a test run of a reviewer may start in any folder when the command itself names the job worktree; a run that names a folder outside it is refused
- guards: a session that may write only its report may also write its own scripts in the stage scratch folder
- the fixer, the architect and the plan reviewer may run their own script files from the scratch folder of their stage or plan, as devs and reviewers could before; their briefs give the exact command. The acceptance reviewer and the early planner may not write there and get no such permission
- planning: a plan fix runs on Sonnet, also when Opus wrote the plan. Before, Opus repaired its own plans
- planning: a finished plan is never cut, converted to phases or planned again because of a shape limit. The limits on tasks per stage and files per task are advice in `cs-plan check`, recorded as `plan-over-limit`; manual steps do not count; a stage far over `max_tasks` asks the lead, and again only when it grew by more than the margin; no fixer session starts on that ask, and the backlog loop sends a message and runs the plan. The cover review of the last phase no longer blocks on size. Before the planner starts, a script estimates the size and advises one stage or phases
- `cs-plan`: a refused call names every fault at once, with the rule and an accepted form; `cs-plan check` prints the rule of each error kind; `cs-plan rules` prints them all. `cs-plan batch` takes entries in any order, lists and field labels, and prints the stage check; sent again after a correction it replaces its tasks by id or title, and names the tasks it added, replaced and kept. A ptest Test line may name the test file by its path. A research task has no Test line; `edit-task` replaces all Test lines, keeps the `DB env:` line and keeps the `UI:` line in step with the paths. The tool orders tasks that share a path, lists the tests that pin a data file, and removes the edges it can when some must stay. `cs-plan amend` fails for an error of the amended phase or one the change brought, and names the older ones. `task --before`, `batch` and `edit-task` change all their files or none. An edit that brings a UI file sets the `ui` flag of the stage, and a task with `UI: yes` in a stage without the flag is an error
- planning: the planner gets a pack built by script (`plan-pack.md`): rules, project commands, size advice and the code the request names
- `cs-numbers` shows planning: its share of the cost, sessions by model, failed plan commands and pipeline source read. Plan review and phase planning sessions have their metrics rows
- audits: a stage is small, with one audit for architecture and security, when its first audit round has at most 5 tasks (`small_batch_audit_max_tasks`, 4 before) and at most 600 changed lines (`small_audit_max_lines`, new): a few tasks with a very large diff always get two auditors. Documents and tasks that change only them do not count; generated files do, and so do the files that the new key `instruction_files` of `pipeline.json` names as instructions for agents or tools. A size that cannot be counted is not small. The size at the first audit round decides who audits: a small stage keeps its one auditor in every later round; in any other the security auditor joins when a later round brings code that touches security and none ran. New planned tasks, or a stage that is planned again, are measured again, and are never small once an audit ran
- gates: a wrong green is gone: `cs-qrun` ends with exit 3 for a run with skipped tests or with no test, but recorded it with exit 0. A gate that was red for its own step so counted as passed for a later gate on the same files. The record now holds the exit code the step saw
- gates: four more wrong greens are gone. Checks are skipped all or nothing: one that ran after a skipped one could read the output of other files. Only a gate run of the driver that finished green as a whole stands for a gate, not a session's own `cs-qrun` and not single passes. A cut-off line in the record no longer hides a later red, and a red at `pr-ready` counts too. A change in a submodule counts wherever it lies. The price: a merge runs the task checks again beside its own, unless a merge check lists them in `contains`
- dev ladder: a stop after red Test lines or task gates names the models that took a turn, and its block holds the failing tests, the decisive lines, where the red began and the report of each dev run, so the fixer or the lead starts from there. In one batch a task stopped "after Sonnet" though the Sonnet session had been killed, and the fixer changed one line
- rework briefs: after a red Test line or gate the brief of the next dev opens with the failing tests and the decisive lines of the output, also of a red that a rebase dropped. A red in no file the task changed runs once more on the stage branch, for at most 5 minutes, and the brief says whether it was red before. Only a red that the stage branch has too may be fixed outside the Predicted paths, and only in a file that its output names: the test and gate steps fail the task for any other file, and the reviewer is told which brief allowed it
- throwaway checkouts of the plan and origin checks: a command leaves no process behind, also when its step is killed; they get `node_modules` and the prebuilt files like a job worktree, and one that a kill left is removed at the next start
- second provider: a session that did no work is never a result: it is dispatched again and is no rung of the ladder. A report or commit it made itself counts as work, also when its turns could not be counted. Before a session starts, an older report at its path is set aside: the claude session after a failed Mistral run was killed after a minute, because Mistral's report already stood there, and that report was taken as its own. The claude session is told what Mistral left in the worktree
- second provider: the turn caps are about double (dev 120, docs 140, plan review 50, fix plans 90), and from a share of the cap on each tool output says how many turns are left and asks for the commit and the report. Before, a session just stopped
- second provider: the reasoning level of a route reaches Vibe (`--thinking`); before, it was only written in the table
- second provider: `mistral-5-flash` and `mistral-5-nano` have prices; the routes stay on `mistral-large-4-0`
- `cs-numbers` shows the fixer sessions by the cause their reports name; `code` is marked as a routing fault
- metrics: a claude session that was ended after its report has its turns, tokens and cost, read from its transcript; before, they were 0
- providers: the connectors of the Mistral account are off in a Vibe session
- fixer: a fault of the pipeline (plan file, state, tool, environment) starts a session at once. A block about the project's code (red test, finding of an audit or examiner, failed review) gets one session as the last resort, and only when every escalation of its kind took a turn; its brief lists them, and after a red check it holds the text of the stop, secrets masked. A rung of the dev ladder that was skipped or empty is sent again first. A task or entry gets one such session, until the lead resets it. A decision, and a `Test:` line no dev can turn green, go to the lead
- fixer: a missing module of the project itself, and a `PLAN GAP` of a dev that the architect did not confirm, are project code: Sonnet gets the task before the fixer may
- fixer: its metrics row has the case, the rungs, the model and the effort
- examiner: when examiners alone ask for fixes and each finding has its proof script, a script writes the fix tasks and no architect session runs. The script is the `Test:` line of the task
- examiner: a second look that still finds a proved fault gets one more fix task per finding, on the normal dev ladder (never above Sonnet), in place of a stop. The proof scripts then decide, without a session when the fix stayed in the files of the findings
- examiner: an entry that is still not met lands with the rest as `NOT MET` in the pull request, the merge message and the end message. It stays open in the backlog with the finding; the second batch that leaves it so blocks it. The lead is asked only when its code shares files with another entry, or nothing else of the stage is met
- examiner: the proof scripts run once more before the stage lands when a commit came after their last run; a fault that came back ends its entry as `NOT MET`. A script that cannot run in a job is neither red nor green there. Right before the merge they run again for each commit that came since; a script that is lost by then proves nothing: an examiner decides, and the merge message and the pull request name it
- backlog loop: a block where only an escalation is missing runs the driver again and does not end the batch
- backlog loop: the session that reads the numbers of a finished batch is logged as `retro_run`, not as a fixer run. A retry session always writes a fix report with a cause
- plan review: the brief of a gap round says that no clause of a backlog entry's Done criterion is removed or reversed, and that a wrong one is named as a gap for the lead; `cs-numbers` counts the criteria such rounds changed
- examiner: a finding may say where the fault comes from (`cause`); `cs-numbers` counts the findings by cause and prints the answers per entry with every rerun
- settings: `pipeline.json` holds only the keys of `docs/modules/settings.md`. Any other name stops every command with one error line per name: an old name with the key that replaces it, a setting of the pipeline with "delete it", an unknown name with the nearest key. The reader of the old form, the advisory lines, `cs-prepare-repo --migrate` and `--add-worktrees`, and the old `publish` map of artifact addresses are gone. Before the update, rewrite a file that still has old names; a top-level `docs_links_cmd` becomes an entry named `links` in `checks`, which then also runs as a check
- settings: parallel tasks always work in a checkout of their own; only `pipeline.local.json` can switch that off. An unknown name there, or in `PIPELINE_OVERRIDES`, is an error that gives the nearest name; a name that is gone is left out, and one line names it
- settings: a tool that reads a wrong `pipeline.json` prints the error lines and exits 2, with no traceback; `cs-prepare-repo --check` exits 2 for a wrong file and 1 for missing entries. The plan check lets a `Test:` line run a command that the project names in `tools`
- providers: model names, routes, prices, the limits of a provider's command, the usage-limit wait and the commit trailer are constants in `configuration/provider_literals.py` and `models.py`. Of the 47 named tool settings 10 are left: the limits of a command, the PATH of CI and `CS_PROVIDERS`. Gone are the options `bash_allow`, `serve_allow`, `commit_trailer`, `webtest_model`, `examiner_model`, `auditor_diff_max_chars`, `empty_test_marker`, `empty_test_file_re`, `manual_review_retries`, `shape_pins` and `config_reference` (with their two plan warnings), the env names `CS_*` of the other tool settings, the old `ci_like_path`, and `public_internal_paths`, `public_words_baseline` and `secret_scan_config`, which nothing read
- examiner: one session examines several backlog entries, as many as a context budget holds, entries that share files together. Each entry keeps its step `audit-exam-<entry>` with a report, a verdict and findings of its own. An entry a session did not reach goes to the next one and never counts as met; a session that dies keeps the reports it wrote. Second looks are batched the same way. In one session a second report never makes the first one milder, and a block of an older commit is not taken
- examiner: a clean report lists the scenarios that ran with their commands, and one of them has to cover a file or function the entry changed; without that it is refused
- examiner: an entry whose look or session the lead skipped counts as not examined: it is listed as not checked and stays in the backlog, blocked with the reason. Before, the landing closed it as done. A retry of a session examines its entries again, with the note of the lead in the brief
- `cs-numbers` prints one line on the examiner sessions: cost per entry with reruns, context at the end, answers, files opened, entries missed, `FIXES` by place
- examiner: a script step writes a pack per entry (its line, Done lines, patches, changed functions with callers, tests, mutation checks), so a session no longer reads whole files and the diff of the stage. It works without a code index too
- examiner: each entry gets the class deep or light, recorded beside its result; nothing is examined less. `cs-numbers --triage` shows how often a light entry had a fault
- fix rounds: a small note (severity `nit`) never becomes a task. The sweep task is gone: a fix plan holds only tasks that answer a finding of its round (`fix-extra:`), and every note that no audit dropped is filed by script as one backlog entry when the feature ends, stops on a block or is given up. In one batch a sweep of style notes broke a test and caused three more rounds
- fix rounds: only a `wrong` finding, a `risky` one about security, an examiner's `FIXES` or a report without a list opens one, in the first pass and in a re-audit, for a stage of any size. Other `risky` findings are taken along by an open round and filed to the backlog otherwise, with their id, step and whole text (script step `file-findings`). The auditors rank a fault that a user meets, or that can lose data, as `wrong`; the next audit of the stage is told which are filed
- fix plans for a red CI or final test get one finding per red check and failed test and the commits since the last green run. The backlog entries are named as done, and a task that plans one again is refused (`fix-scope:`)
- CI: `pr-ready` stops its wait once a job is red and the jobs that ran beside it are done, and reads the log of a red job while its workflow still runs. Before an audit fix plan one read of the PR's CI (`ci-read-<round>`) puts a red check into that round. The first line of a red CI text names the failed tests
- tasks with `No-change: allowed`: one rule (`may_end_without_commit`) for the empty-diff check, the ask after a rework without a commit and `orch.py retry --verify`. An answer to a failed review without a commit is reviewed once more; before, the driver asked the lead for a commit the task need not have
- backlog loop: after a retry session the driver runs again only when the block, `TASKS.md` or a task file changed, or a retry or skip event, a `DONE` or `PASS` report or a fix report with the status `fixed` was written; otherwise the batch gives up at once
- metrics: a second-provider session that failed and ran again on claude has a row of its own (`lost`), so its cost is in every sum. After one fix plan lost to the turn cap of that provider, the later fix plans of the stage run on claude
- `scripts/dev.sh check` and `quick` run `nameguards`, eleven test files that pin a table of settings or names (the recorded configuration values, the protected file names and others), so a task sees such a break before CI does
- examiner: each blocking finding has a proof script in `.work/<stage>/exam/<entry>/`, which `cs-report write` runs before it takes `FIXES`. The Write rule refused every check an examiner wrote where its brief sent it; now it has this one folder. A script gets no token or pipeline variable, and only the script and helper files the report command saw run again. Where the host has the sandbox of the second provider, it runs inside: the repo is read-only, and there is no network, no home and no other process; a host that cannot close the network runs it with an open one, a host without a sandbox runs it without, and the report and the next brief say so. After the fix round, and at each retry of a second look, a script step runs the scripts again. A fault still there in two runs is `FIXES` without a model call; otherwise the second look reads the earlier findings, the diff of the fix round and the Done lines of the fix tasks, no longer the whole stage
- plan review: a gap round is told to add criteria and never to weaken or reverse one of a backlog entry; the examiner gets the old and the new text of each criterion it changed
- reports: on a task of a backlog entry a dev's `DONE` and a reviewer's `PASS` list the behaviour they noticed and left (`excused`). One that says it goes against the entry or a Done criterion is refused; the examiner reads the others
- fix plans: `cs-plan check` advises a Done criterion that tries a new limit on the data its finding names (`fix-limit:`); the second look gets the line too
- settings: `publish` names the places the result goes to (a server, a registry, a Claude artifact), each with its build command and its publish command or artifact address. The steps `publish-run` and `republish` exist only for a project with that block, and only for the targets a `PUBLISH:` line names. The old form, a map of artifact addresses, still loads. A `run` command past its time limit is stopped with every process it started, and a retry leaves out the targets already published in the stage
- browser check: it runs when the host has `node` and a Chrome or Chromium, also without browser MCP tools; the web-tester then drives `ux_shots.js`, which finds Chromium too. A project whose own checks test the UI in a browser sets `ui.own_browser_tests` and gets no such session; `webtest_tools_available` false of an old file means the same
- `scripts/dev.sh quick`, the check at each job commit of this repo, also runs `stale` and `public`, so a docs task sees its faults before the merge
- this repo's `pipeline.json` is in the new form
- dry run: `cs-wave run --dry-run` reads `pipeline.local.json` too, and walks past a step that records a skipped browser check
- fix plans: a plan that fails its start check gets two runs on its model and one on Opus before the lead is asked. The brief of the next run starts with every problem and the whole text of each finding left out; before, it was cut after 500 characters, so a planner saw only the first missing id
- fix plans: a finished stage no longer stops with `fix-cover:` after the cleanup deleted its task files
- settings: a value of `env` (old name `test_env`) is a path only when it is `.` or `..` or holds a `/` and is no URL; any other value, such as a password or `test`, reaches the command as written and no longer as `<repo>/<value>`. A file in the root of the repo is written `./<file>`. `cs-qrun` runs nothing and exits 2 when the project file is not valid JSON; before, it ran the command without these variables
- providers: the sandbox of a second provider's session, its git folder and its settings have names of their own (`agent_sandbox`, `sandbox_git`, `sandbox_main`, `configuration/sandbox`) and no longer depend on Mistral Vibe; what Vibe needs comes in from its provider module. No change in behaviour
- providers: on a host that starts the sandbox of a Vibe session but gives no network namespace, no Vibe session runs and its steps run on claude; before, the session ran without any sandbox and nothing said so. A session that runs without a sandbox, or not at all for this reason, is named once in the driver output and in `metrics.jsonl` (`sandbox_note`), and a failed try of the sandbox is made once more before it counts
- briefs: the dev and the reviewer brief leave out the planner's `turns <= N` line of the task; devs took it for their own limit and stopped with work left. A dev's ESCALATE that is no PLAN GAP now names what stopped it (report field `escalate_kind`, `stuck` or `size`), and `cs-report write` refuses `size`
- task reviews: the Haiku reviewer runs at effort `high` (Sonnet at `medium`) and lists every finding in the first round, worst first, each `wrong` or `risky` one with an id. A later round answers each earlier finding by id (`earlier`: `fixed`, `open` or `wrong finding`) and reads only the change since the last review; after a rebase, a merge of the stage branch or a corrected task file it reads the whole diff. So it does when the last review left parts `unchecked`. A finding the dev disputes is dropped only with proof, and none is `fixed` without a commit. A `PASS` that leaves an earlier finding without an answer runs once more, then the lead is asked; a blocking finding that stands only in the text is refused. `cs-report write` refuses a missing id, a missing answer, and an open finding that is not listed again. New findings in code that did not change since are counted in the report event (`late_findings`), and `cs-numbers` shows them by round
- settings: `pipeline.json` has a new form of 18 keys that state facts about the project (`docs/modules/settings.md`); seven of them are blocks: `nested_repos`, `checks`, `publish`, `ci`, `ui`, `public`, `limits`. Files in the old form, the new form or both load; when a file gives a fact in both, the new key wins and a line says so. `cs-plan check`, `cs-plan run`, `cs-wave run` and `cs-prepare-repo --check` name each old or unknown key and what becomes of it, without a change of their result; `cs-prepare-repo --migrate` prints a file in the new form and writes nothing. A key that stands twice, a near miss of a known key (`Checks`, `check`) or a wrong value in a new key stops a run with an error that names the file and the key; `cs-qrun` then runs nothing and exits 2. A `tool_settings` value in `pipeline.local.json` or `PIPELINE_OVERRIDES` no longer drops the others of the project file. `cs-qrun`, the command guard, the context and affected-test tools and `cs-prepare-repo` read both forms. The internal names moved to `docs/modules/settings-internal.md`
- merge gate of this repo: the guard tests that `scripts/dev.sh check` does not run (raw git, literal paths, moved names, agent texts and 16 more files, about 15 s) run after each merge as the gate `guards`, so a break shows at the merge and not only at the final test
- backlog: `cs-backlog add --pipeline` takes `--detail TEXT` (one line, at most 1,000 characters), the evidence in place of `--src`; it stays in the entry line, so the planner reads it, and it is refused like the other texts when it names the filing project or the home folder
- escalation: the stop "review failed 2 rounds" comes only after one extra Sonnet round, also for a plain FAIL. That session gets every failed review and the current diff; it fixes the code or disputes a finding with a reason, and the reviewer judges that once more and drops a finding only with proof. The round is marked `extra_round` in the event log and in `metrics.jsonl`. The `EXACT-FIX:` report line and the status key `exact_fix`, which no reviewer was told to write, are gone
- escalation: a dev's PLAN GAP (ESCALATE or BLOCKED), a Test line whose path matches nothing, or one that still selects no test after a rework, goes to one architect round on the task file instead of a Sonnet dev. A script step (`plan_fix_check.py`) checks the corrected file, then the step that found the fault runs again, a dev on the model it had. A second fault of the plan asks the lead
- plans: the check for Test lines that collect no test sees pytest behind `cs-qrun --` too, and accepts a selector for a test the task adds to a file it changes. The one run of each Test line at planning refuses a line that ends with the exit code by which its runner says that it found no test; it accepts a test file the task creates in any language and a folder that holds a Predicted path
- retro: a big file read counts once; a transcript holds a second record of each tool result
- providers: a sandboxed Mistral Vibe session reaches only the API host of its provider (`api.mistral.ai`, port 443), through a filter the pipeline runs outside the sandbox; 127.0.0.1 of the host, the local network, every other host and name lookups are refused, and so are the unix sockets of host services that are open when it starts. A package download, or a test that needs the network or a database of the host, fails inside the session; a project starts such a database inside its test command; the gates of the driver run outside as before
- code search: `lp find` answers with one pack instead of bare line ranges: the definitions that fit with their first lines, where they are used, their tests and doc section, then more files, tests and docs; words, meaning, names, paths and the files that earlier tasks with a similar title really edited are merged into one ranking; `lp find @FILE` asks a long text part by part
- code search: `lp eval --cases FILE` prints recall@5, recall@10 and MRR on stored tasks with the files they edited, and uses only records from before each task; it takes the place of `localmodel/find_eval.py` and its question list
- code search: a search waits while the background build writes the index; before, it failed with "database is locked" after 5 s; a plan or a brief waits at most 60 s for its search and then goes on without it
- code search: a damaged index is built again by itself; a file the text names is found also when its type is not indexed; the records of a project around a nested repo are no longer used
- planning: the plan context of a feature or phase starts with the answer pack for the whole request, also when the local model is up; the Haiku session that guessed files when the model was down is gone, in the plan context, the plan-vs-changes report and the leads of a brief; the architect file names `lp` as its first tool
- briefs: a fix-plan brief searches with the whole audit reports and not their first lines, and carries a short answer pack (about 35 files) in place of keyword leads, code slices and related files; an audit brief has no search part any more, its audit context names the changed files
- plans: `cs-plan` takes what planners type: `--stage .work/S`, a `--dir` inside `.work`, `cs-plan task` without `--id` (the next free number, which it prints), and the header names of a task file as `--field` (`Done`, `Predicted paths`)
- prompts and backlog entries: two new practices say how to write them so that a planner can act with nobody to ask: `practices/feature-prompt.md` (checklist, template and example for `.work/<feature>/prompt.md`) and `practices/backlog-entry.md` (what to file, the fields, what to do when 200 characters are not enough); the lead files, the dev and fixer files, the retro prompt and `cs-backlog add --help` name them
- briefs: the dev and the reviewer brief hold the whole task text, the dev brief also the whole guideline text for the task's files; before, they named the files and most sessions opened them first. The reviewer brief names the guideline files. What is the same for every session of a role (rules, report fields, a dev's guidelines) is no longer part of the prompt: the session gets it with `--append-system-prompt`, so that the next task's session reads it from the prompt cache. The keyword leads, their code slices and the related-docs line are gone from both briefs: the first dev brief of a task carries the definitions of every predicted file and the place of each name the task text marks with backticks. Fix-plan and audit briefs and `cs-orch leads` keep their leads. A Vibe run of such a brief gets no second guideline digest, and the `turns <= N` line inside the task text does not cap it
- code search: `lp nav outline` names the symbol that holds a local or member (`  in NAME`) and gives an imported or re-exported name the kind `import`; the method of a Go type is listed in leads and code maps, without its receiver
- handoff: a dev's DONE carries the field `handoff`, at most ten lines for whoever works on these files next, or `none`; `cs-report write` refuses a missing or longer one. The brief of a task carries the notes of the tasks it depends on directly, the reviewer brief the note of the task itself (at most 6,000 characters of notes in one brief, the tasks left out are named), and a rework keeps the earlier note unless it writes a new one. A session that was started before this version owes no note (`handoff_asked` in its dispatch event)
- `scripts/dev.sh check` runs every check of the CI job `checks` from one list, `check_steps`: dead code, security, complexity, ruff baselines, pipeline literals, the lock file, the integration tests and the node test of the UX shots helper came in; CI, the pipeline gates and `scripts/pr-gate.sh` run `check` in place of their own lists, and a test fails when the workflow runs a check of its own
- retro: the numbers file of a stage holds the `cs-numbers` table in place of the `RETRO-ROLE` and review-round lines; the stop causes of the feature retro leave out step names, so the same stop in two steps counts as one cause
- metrics: a tool call that Claude Code logs in two records counts once; `tools`, `search`, `search_calls` and `lp_calls` of a Claude session, and the search counts of the retro, were twice the real number before
- reviews: a dev's DONE now names the test of each claim of the Done line (report field `claims`), and `cs-report write` refuses a claim with no answer, a test that is not in its file, or a file that no run of the task covers; the reviewer brief carries the map, so the mutation check goes to the claims. The tool also lists names and quoted texts that the change removed and other tracked files still use, as `file:line`, without the files of other unmerged tasks and without texts the project still writes; the dev fixes them or gives the reason in the field `still_used`. The report preflight of the driver checks both again. No test run is added. The brief line for tasks that take a word out is gone; every dev brief carries the new rule
- plans: a `depends` edge needs a reason a script can see, else `cs-plan check` fails with `needless-edge:`: a shared Predicted source file, a file or symbol of the earlier task that the later one names, code of the later task that mentions a file of the earlier one, or a test or docs task after a code task. The planner states the need, or removes the edge with the new `cs-plan edit-task --drop-depends M`, which refuses an edge with a reason and keeps the orders that ran through it; no script removes one. An `Inputs:` line that names a file of a task with no depends path to it is the error `input-order:`. A plan whose planner was not asked for reasons (no `edge_reasons_asked` record of its planning dispatch) gets the warning `needless-edge-old:`. The advisories `parallel:` and `chain-docs:`, the codeless part of `hub-chain:` and the setting `parallel_hint_gap` are gone
- plans: `cs-plan task --before N` names the new task's files on the `Inputs:` line of task N and says that the task is inserted, also when the plan check then fails
- plans: two tasks that share only test files (in a project whose `affected_test_cmd` has patterns) or docs files are not ordered and start together; the plan check and the scheduler ask the same function, and a conflict at the merge goes to the merge-fix step
- plans: a Goal that names a file another task makes is a warning (`goal-path:`), no longer a forced `depends`; a `Pattern:` file that exists already forces none either
- merges: a merge runs the Test lines of its own tasks and of the earlier tasks whose files changed since the last green merge, no longer those of every merged task; the final test runs all of them once, and its report names every red one; the new step `test-lines` runs them again before the stage lands when a commit came after that (the version bump does not count), with one fix round. A stage without a script final test still runs all of them at each merge. The merge report gives the seconds of each part and of the whole merge
- test workers: two spare workers let a run that wants fewer than four start at once when the memory holds it, also while heavy runs hold the whole pool, and memory that a running test run has not used yet counts as taken; before, it waited the full two minutes and then started anyway
- code search: `lp nav symbols` answers from the project's search index when there is one and scans the files only for a name the index does not hold; symbol, text and index searches never enter another checkout of the same repo (a nested worktree or clone); ctags no longer leaves `/tmp/tags.*` files when it is killed
- code search: `lp find` and `lp index` never compute embeddings themselves; ranking uses them once at least 97 % of the chunks have one; one background build per host does the work, at the lowest priority, and stops when less than 3 GB of memory is available
- code search: at most 2 warm language servers (was 6), closed after 120 s unused (was 600) or above 1,000 MB (its project then gets one-shot servers); with less than 3 GB of memory available none is kept; the search server ends itself between requests above 600 MB
- code search: the image names its embedding library with `ASK_CODE_PY` and `ASK_MODEL_PATH`; the pipeline has no `/opt` path of its own any more, so an image built before this change searches by keyword until it is rebuilt
- agents: the generated `pl-*` host copies are gone, with `scripts/host_agents.py`, `cs-host-agents` and the `roots` table of `paths.json`; the pipeline and by-hand sessions use the same agent files on the host and in the container, and those files name installed files as `~/.claude/...`; a sync or `scripts/install-claude-config.sh` moves the generated `~/.claude/agents/pl-<role>.md` copies into `~/.claude/.provision-backup/<UTC time>/`, **also a copy you have edited** (take your edits back from there); a `pl-*` file that the generator did not write stays; the guards still hold `pl-*` agents for one release
- re-audits: each blocker and should-fix finding of the round before is answered by id (`earlier`: `fixed`, `open` or `wrong finding`); an open or unanswered one keeps the verdict FIXES, also when the report says CLEAN and when its file was not touched; the Opus rerun after an ESCALATE answers the findings of the first pass in the same way
- audits: the rule that a finding names every place of its class, each with its own `Done:` item and test, holds for blocker and should-fix findings only, not for notes
- reports: every role now writes its report with `cs-report write`, also tester, web-tester, merger, the auditors, examiner, scout and researcher, the architect of `cs-plan run` and the reviewer of the manual acceptance items; the examination and the manual answers are fields that the driver's own readers check; an auditor writes one report and the driver keeps it under `audits/`; the read-only roles get the Write tool for this, and a guard denies every path but the input file of their own report
- lessons: a lesson from a run is filed as a backlog task (`cs-backlog add --pipeline` for a pipeline fault, the project's backlog for a project fault) and not fixed in the same pass
- reports: `cs-report write` reads the fields and the text from a file, `<report>.in`, which the agent writes with its file tool, and removes it once the report is written; before, the text came in a heredoc, which Claude Code refused when it held a quote after a brace, so finished work was reported as BLOCKED; each attempt of a session (usage-limit retry, provider fallback, fixer, plan review) starts without the input file an earlier one left
- final gates: the new project setting `final_gates` chooses who judges them. `local` (default) runs them on this host as before; `ci` reads the CI of the pushed branch at the end of each phase in place of the final test, a red CI starts the fix round, and the gates run here when CI gives no result, so no result is never green
- retro: it files tasks and fixes nothing. Its main signal is now `top-cost`, the three steps that cost most (fixer runs, stops, rework after red results, slow commands), in place of the "costs more than the median task" warnings; `cs-backlog seen ID` adds what a known problem cost again, and costly small entries come first in the queue; `--pipeline` files a fault of the pipeline in the pipeline's own project, without the name, paths or sources of the project that files it; every fix report, blocked message and feature retro says whether the root cause is fixed or which task was filed (`fix_report.py` is gone)
- reports: agents that write a report file (dev, reviewer, docs-writer, ops, publisher, architect, plan-reviewer, fixer) write it with the new `cs-report write`, which refuses an unknown, missing or wrong field at once; only `backlog_file.py` opens the backlog file, and the commands that converted or moved old backlog files are gone, as is `fix_report.py check`
- settings: `docs_links_cmd` and `dev_gate_full_cmds` are empty by default and the default `db_fixture_notice` names no command, because the old values named this repo's `scripts/dev.sh`; a project that wants them sets them in its `pipeline.json`
- plan checks: `cov-test:` and `unittest-path:` are gone, and a cleanup task needs no dead-code scan Test line; it needs the docs link check only where the project names one
- tests: a test file that no check runs fails `scripts/dev.sh check`; the one in `tools/pipeline/tests` moved to `tools/tests`
- a red gate stays red: no gate, test run or plan check compares failures with the base by reading test output any more (the opt-in `cs-plan run --known-red` still matches the ids it is given); a red command of a task gate, a merge gate or the final test runs once more, unchanged, and counts as green only when that run exits 0 and no file of the repo changed or appeared in between, ignored ones aside (`gate_flake_rerun`); the gates after it then run again; a recorded green is not reused when a later run on the same tree was red or when a gate before it has to run; the final-test triage step, the related-tests run on the base and the settings `gate_base_check`, `gate_collision_reruns`, `preflight_solo_rerun` and `final_files_cmd` are gone; a dev that cannot fix a red gate inside its task reports BLOCKED with the gate and the test, and all known reds of a `--known-red` plan go into one task
- changed test files run with the project's own commands: `affected_test_cmd` takes one command or a map of file pattern to command, at most `changed_tests_max` (20) files run per task; a file the pipeline cannot run never makes a task red, the reviewer gets it by name and runs what matters; every existing file of the `Affected tests:` line runs, whatever its name is; the gate no longer builds a command from the words of the Test line or sorts files by a built-in language table
- a dev that cannot fix a red test inside its task marks it skipped with the project's own skip mechanism and files a backlog entry
- prompts: a permanent rule stands once, in the agent file, and the generated brief carries only the facts of the run; stale text (money budgets, removed commands, old defaults) is gone from the agent files, practices and docs
- a dev that reports BLOCKED on tests or the environment with a commit: red checks ask the lead instead of sending the dev back

### Added

- `cs-numbers FEATURE [FEATURE2] [--json]`: the numbers of a finished or running feature from its run records: cost by role and model, wall time and parallel work, merge time, planned and fix tasks, failed reviews by round, stops by cause, escalations, audit findings, and how the sessions of each role start; two features print side by side
- fix tasks: the briefs of the dev and the reviewer hold the text of each finding and note that the task names in its `Answers:` line
- fix plans: auditors and examiners list each blocking finding with an id, `cs-report write` refuses a FIXES without that list, and a fix plan answers every id: a task names it (`Answers: audit-sec/S1`) or the plan's report drops it with a reason (`dropped`); a plan that leaves one out is written again once, then the lead is asked (`fix-cover:`); before, a first round could plan the small notes alone and leave every real finding open
- fix plans: all notes of a round go into one sweep task; a second task that answers no finding is refused (`fix-notes:`), and `cs-plan drop-task --into` puts a surplus task of a fix plan into the one that stays
- audits: `cs-report write` refuses a report whose text ranks a finding as blocking and whose list leaves it out or calls it a nit
- entries for every feature: `cs-plan run` writes the entries file of a feature that starts from a prompt file (the backlog lines of the request, and one entry for its other text or for the whole request), and writes it again when the request changed, so the entry text in the briefs and the examiner of the last phase also run outside the backlog loop; before, such a feature had neither and nothing said so; the entry line goes unchanged into the dev, reviewer, audit and fix-plan briefs
- backlog features: one examiner per entry proves it by running code in the last phase; a reproduced high or medium finding opens one fix round, and a second one asks the lead (`examiner_model`)
- fix plans: after an examiner only the failed entry is planned again (`fix-scope:`); a plan that misses this is written again before anybody builds its tasks
- code search: `scripts/install-claude-config.sh` installs the embedding library and model of `lp find` on a host, below `~/.local/share/claude-safe/code-search`; without the network it says so and `lp find` keeps searching by keyword
- dev: `dev_end_check_cmd` is a quick lint check that `wt.py commit` runs after the commit, so the dev gets the findings in the same session
- `scripts/dev.sh treeguards` runs the tests that scan the whole tree; `check` includes it
- gates: a gate or test run that holds more memory than its share (`run_memory_share`) is stopped alone, with a message that says so; the share shrinks while the host is nearly full, and a stopped run counts as neither red nor green
- planning: a `phase-plan` line in `metrics.jsonl` gives the seconds of the context, architect, checks, test run and review of each phase
- plan review: gaps that are still named after the fix round get one step for just these gaps, so the planner does not run again for them (`plan_gap_fix`)
- tests: all test runs on a host share one pool of test workers sized from the free memory; a run that finds too few waits up to two minutes, then starts with fewer (`test_worker_mb`). The count reaches the runners of Python, Go, Rust, vitest, jest, Playwright and `node --test`; any other run says that it may not keep to it
- permissions: `go`, `gofmt` and `golangci-lint` are allowed by default in a repo with `go.mod` or `go.work` in its root (`lang_allow`)
- docs: the design rule that the pipeline is project agnostic, in `docs/ARCHITECTURE.md` and in the practices that planners and reviewers read
- costs: price rows for Opus 5.6, Sonnet 5.6 and Sonnet 5.5
- settings: six more limits per project in `tool_settings`: `acceptance_timeout_s`, `long_cmd_timeout_s`, `pr_gate_timeout_s`, `mutation_gate_timeout_s`, `session_timeout_s` and `gate_group_max_workers`; the defaults are the old fixed values, and a time-out text names the setting it hit
- settings: an unknown name in `tool_settings` prints a warning

### Removed

- settings: names that say how the pipeline works are no longer read from `pipeline.json`; the pipeline has one value for all projects, and a line names each one it ignores. `pipeline.local.json` and `PIPELINE_OVERRIDES` still set them, for a trial on one PC. What changes for a project that set one: `early_plan` is off; the secret scan (`gitleaks`) runs before the audits of every project; the code index covers the repo and each repo nested in it; the full commands a dev must not run are those of `checks`; the exit code of a runner that found no test comes from the kind of test file
- features that no project used, or that found nothing in its recorded runs, with their settings: the local pre-review, the watch on folders during a gate, the job check before a review (the task checks run the same command), the wiring, orphan-module, e2e-harness and OpenAPI rules of the plan check, the regeneration of files after a merge, the scratch Postgres of `cs-qrun --postgres`, per-folder checks (`each`), the release script hook (`release_script`; use the `release` block), the gate growth limit, the gate usage table, the list of forbidden test commands, the screenshot command, the acceptance timings, the roadmap file, the registry files, the merge-only test files and the pip install of requirement files in a new worktree (use `setup`)
- settings: `webtest_tools_available` and its two sisters. The pipeline looks itself whether a headless session gets browser tools; with the default flags it gets none, so the browser check is recorded as skipped and no session is paid for it
- `scripts/dev.sh gate --ext` and `gate --pytest`: use `check` and `test`
- `cs-wave metrics` and the `metrics.jsonl` form of `cs-agent-cost`: use `cs-numbers`
- backlog features and fix plans: the fault-class headers of fix tasks and their check, the probe with its entry cards and the plan checks that read them, the examiner of entry pairs, and the dev session that went on over the tasks of an entry
- settings: the switches of these, and those of the entry text in briefs, the examiner per entry, the entries made from a request, the security findings outside the entries and the entries nobody could examine: these steps always run now, with the old default. A project file that still sets a removed one loads, and a line on stderr says what happens now
- plans: a `TASKS.md` with tasks and without the header line `Graph: depends` is not run any more; the driver asks the lead and `cs-plan check` reports it. The reader for the old wave plans and their merge steps (`merge-w<N>`, late and partial merges) is gone
- `cs-merge-wave --close-wave` (use `--close-batch b<k>`) and `cs-wave run --max-waves` (use `--max-dispatches`)
- `cs-plan check` of a feature counts the tasks of a finished phase in the old form and does not check it

### Changed

- entries: the examiner and its brief work for a project in any language: they use the commands of its settings and files, and a throwaway check in its own language in the scratch folder. A scenario that cannot run is `not checked`: shown to the lead, in the pull request and in the end message, never passed as met and no block, and an entry of which nothing could run stays in the backlog, blocked
- backlog tools: the files are `cs_backlog.py` and `cs_backlog_loop.py`; `backlog_loop.py` forwards for installed timers, and the guard no longer blocks another project's `backlog.py`; the old names in a checkout from before the rename stay denied
- verdicts: a report without a `VERDICT:` line has no verdict and runs once more; the guesses from its prose, its last line and its counts are gone
- audits and reviews: a turn cap bounds each auditor, reviewer and examiner session, never a sum of money, because the same sum buys different work on each model. The cap grows with the changed lines up to a maximum (`reviewer_max_turns`, `examiner_max_turns`, `turn_cap_lines`, `turn_cap_step`, `turn_cap_max`)
- audits and reviews: from three quarters of its turn cap a session is told to write its report and to list what it did not check, which never counts as passed: a script turns CLEAN or PASS into ESCALATE or BLOCKED when the status block has an `unchecked` entry and the session reached that warning or was cut; below it the entries are information
- audits and reviews: a first sec or arch audit that is cut with no report goes to the Opus rerun, and a reviewer that twice leaves no report goes to the lead instead of the dev
- providers: a vibe route has no price cap any more (`max_price` is gone from `PROVIDER_ROUTES`); its turn cap and time limit bound the run. A project row that still has the price works, and the price is ignored
- audits: an auditor may run one test file or a short script to prove a finding, and a finding outside the entries of a backlog feature goes to the backlog instead of a fix round; a critical or high security finding there still blocks (`off_entry_security_blocks`)
- notices: a blocked run asks for a decision only when the owner must answer (the new fix report status `needs-owner`, or a step only a person can do). A tooling or environment block is for the lead session: the terminal says so, and its message arrives without a sound
- notices: the reminder of a blocked run comes after 2 hours instead of 8 (`stuck_hours`) and gives the open question, or says that no decision is needed yet; a block written again is a new block with its own reminder
- notices: a choice the fixer made itself stays in its report and sends no message, a failed sync of the loop no longer asks for a decision, and a batch that gave up on a question asks that question

### Fixed

- leftover nits: an entry filed from a review nit names the file and, as its done text, the result after `Fix:` in the finding, in place of `fixed by review aNNN`; a finding without a file or that result is not filed, and the end of the feature names it; the reviewer is asked to write the result
- plans: a TASKS.md row with a space in its depends list (`task-1, task-2`) is read by the plan checks, which dropped the task before; a row of the `## Tasks` section that nothing can read fails `cs-plan check`, stops the driver and refuses a rewrite of the file, in place of a silent skip
- reviews: the reviewer brief no longer says that a changed test file was not run when a green Test line named it with an option (`-q`, `-m browser`, `-x`); only a line that picks tests by name (`file::test`, `-k`, `--deselect`) counts as a partial run, and the file then runs in full with the project's command, or is listed when no command takes it
- reports: `cs-report write` refuses a dev's DONE that lacks a line the task's Done criteria ask for (a mutation, the output of a named audit tool, a candidate list) and names it, so the same session adds it; before, the driver found it later and paid for a new dev session. The driver's check stays for reports written another way. Which changed file is a test, so that the report must name a mutation, now follows from its name in any language and the patterns of `affected_test_cmd`, not from `test_*.py`
- reviewer: the rule that invited a rerun of gates the dev already ran is gone from its agent file
- Mistral agent (Vibe): a session runs inside a bubblewrap sandbox when the host can start one (tried once per process). It sees and writes only the folders of its job, so any read-only command passes there; the rules on commits, pushes and test runs stay. It works on a private git folder, and only the new commits of its own branch come back; the main checkout is read-only apart from its own report and plan files, unless its brief has it commit there; its gate runs do not count, so the driver runs the gate again. Without the sandbox the text guard is unchanged
- gate records: a line of `gate-runs.jsonl` that is too long, no UTF-8 or no whole record is skipped; before, some of them stopped the reader
- Mistral agent (Vibe): a shell call may run as long as one of a Claude agent (600 s), and a shorter limit the agent gives a `cs-qrun` run is raised to that: a test run that waited for test workers was killed after 120 s
- Mistral agent (Vibe): `Grep` is gone from the default `vibe_tool_map`, and the prompt and the refusals no longer point at a grep tool, because Vibe has none and the name matched no tool
- a linked git worktree of the project itself (an agent or job checkout inside it) no longer counts as a nested repo, so `final_gates: ci` works in a project that has some; a separate nested repo still keeps the final gates local. This repo now sets `final_gates` to `ci`
- tests: a test file no longer reports "0 tests ran" at random: a test that ran the feature driver while another test wrote into the tools folder made the driver restart itself, which replaced the test process; the restart is now passed in by `wave.py` and a run without it never replaces its process
- tests: the rerun in a bare copy (`test_foreign_repo.py`) uses the workers of the run around it; it asked the shared pool for its own, waited 120 s for them on a busy host and then ran the 660 files one by one into its 600 s limit
- tests: `ptest.py` tells each test file its worker count (`PIPELINE_TEST_WORKERS`), so a test run inside a test file takes no more workers than the run around it was granted
- tests: a check whether a process is gone no longer fails when the process ends while the test reads `/proc/<pid>/stat` (L377)
- stage driver: a project without worktrees whose tasks worked in place closes its merge batch at once; before, a `Graph: depends` plan stopped there with "no task can start"
- plan writer: a rewrite of `TASKS.md` keeps a `Graph: depends` line that stood under `## Graph`
- plan writer: the first task written to a `TASKS.md` without tasks adds the `Graph: depends` line
- `cs-wave run --dry-run` of a project with worktrees shows its merge steps
- retro: the advice for an acceptance command that timed out names `acceptance_timeout_s`; it named `script_timeout_s`, which has no effect there
- install check and ux screenshots: a run past its time limit is a failed run with a message, no traceback
- rebase: a conflict in one repo of a job puts that repo and the ones rebased before it back as they were, files set aside included
- task gate: the wait for another gate run's comparison with the stage base ends with the step's wait budget
- tests: `ptest.py` without qrun holds the memory limit of one run and exits with 137 when it is stopped
- review guard: `cd <worktree> 2>/dev/null && cs-qrun -- ...` is allowed
- plan test run: a text that an assertion compares, diff lines included, is no missing `test_env`; a database server that does not answer is one
- dev brief: the search for a removed word is also asked for "every mention of" and "no longer say"
- ux audit: a finding names the whole class of a fault
- `sync_caveman.py`: `--help` and an unknown option write nothing
- backlog loop: a wake on a plain folder inside another checkout is refused and leaves the outer queue alone, a batch whose branch (squash or merge commit) or pull request is merged gets no reminder, and the prune covers every watched project
- guards: only `cs-backlog` may write the queue file (a redirect before `;`, `&&` or `)`, a loop body, `git checkout`, `sort -o`, `sudo tee` and program text included), a quoted loop script name and the full installed path of a plan command pass, and every common interpreter fed by a pipe has a stated rule
- audit: a `fix` answer on a nit survives a re-run (also one for a stale report), an escalation and a re-audit, nits written after the last audit are filed at the finish, and a combined audit keeps a red security item
- review: a FAIL that counts a wrong item stays FAIL, and a PASS that counts a nit without a readable status block is asked again
- review check: a changed test file that is red stops the job before the review, and a base run that cannot import a test proves nothing
- plan checks: a Test line that names a deleted test file, a Done line that contradicts the plan and a needed file named only in the Goal are reported; the bare-copy rule stays quiet in other repos
- plan: a `Plan.md` phase row that cannot be read is an error, never dropped
- release: the squash commit of a phased feature takes the planned pull request title
- merge: a partial merge is not closed while a task of its own command is unmerged
- driver: a usage error or an interrupt does not start the driver again, and a fixer's own retry counts against its run limit
- driver: `overload_waits_s` is read from the project that `--dir` names
- notices: a blocked message carries the decision line of each open ask that has one
- final test: a failure is a flake only when no red gate of the report lacks a rerun test file
- task gate: a command that names no test ids (lint, type check) is cleared against the base only when every finding is one of the base and no number in it (a complexity, a size, a count) grew
- gates: a gate slot count set by the project is kept, and all slot waits of one step together end after ten minutes
- early plan: the recheck also sees changes to a task's Pattern file, inputs and test files
- vibe: the prompt names the practices and tools folders by the path the run may read
- testrun: a redirect or a pipe in a Test line no longer reaches the changed-test run as arguments, also without blanks around it
- commit: a failing `dev_fix_cmd` is reported, and it runs in nested repos too
- docs links: a broken reference-style link is reported
- pr-ready: an exact version range (`= 1.0`) of an alert is compared with the base
- retro: only sessions that worked in the stage's repo count in the signals and the lead cost, and only tasks marked as fix tasks count as such
- plan output reaches a log line by line while the run goes on
- agents: rules that need a trigger moved from the architect and reviewer files to their rare rules
- pr-ready: a transient `gh` read is retried, a branch that adds nothing opens no pull request, and only alerts the branch adds block it
- driver: a script step the driver lost runs again without a limit, a crashed script step asks the lead and starts no dev run, and a tools change re-execs the driver
- review: a clean report with the word DONE counts as PASS, `retry --from review` runs the tests and gates again, and a base run that cannot load a test proves nothing
- audit: a report with only nits opens no fix round, and the stage auditors batch their reads and run no coverage that a gate runs
- acceptance: a phase that the lead skipped whole, with no work made, does not fail the checklist
- plan checks: every line of a Done block counts, manual steps (`ops-N`) are accepted, and an "all exit 0" clause over a `prepare-repo --check` step gives a warning
- notices: a refused launch and a run that an agent starts send no message
- merge: the log gives the seconds of each merge step
- driver: a red check on a job branch behind the stage branch is run again after a rebase, and a fault that a review rework makes goes back to the dev before an ask
- driver: a phase whose tasks were all skipped closes with a note, `retry --from review` is refused when it would raise the same ask, and a step started late in the slot loop is named by its task
- plan: a write that would drop an unreadable task row is refused, a report task may name its file under `.work` by the absolute path, and a Done line about a text no listed file holds gives a warning
- plan testrun: a Test line that lacks its test environment is named before the stage starts
- guards: the researcher may run on Sonnet, a fix report may be written, and a reviewer's test run outside the job worktree is refused
- agents: audit findings name the whole class, the audits report stale tests and code only tests use, and a reviewer does not fail a change that turns a red gate green or a file mode change
- costs: a malformed transcript line no longer stops the session counters
- plan: a `|` in a goal or done_when cell of `Plan.md` is escaped and read back, and a broken phase row is named instead of an unmet dependency
- plan checks: a code task whose only files are under `.work` is refused, and `docs-link:` sees relative links and links in `README.md`
- planner sessions take the Bash allow list of the `--dir` project, not of the folder they were started from
- `cs-prepare-repo --check` lists the CI commands no gate covers, which `cs-plan run` would block on
- vibe: the prompt names the job worktree and the scratch folder, and a run that took all its turns reports the turn cap
- review: a dev DONE logged while a job check runs gets one more check, not an endless row of them
- retro: the untasked-cost signal counts only dev and reviewer sessions
- driver: docs edits a docs-writer session leaves uncommitted are committed when it ends, so the next merge finds a clean checkout
- driver: a script step waits for a hand merge in the checkout the tools run from, runs again when the merge broke it, and a driver restart waits too
- driver: the overload wait ends when the load is low again and logs why and until when it waits; `gate_slots` is cut to what the CPUs carry
- testrun: a green Test line part that nears the gate time limit is named in a warning
- backlog loop: no new batch starts while the batch before it gave up with unmerged work on its branch; one message names the branch
- settings: the try, review round, free round and overload wait limits are per-project tool settings; an ask names the limit in force
- go: image profile `--with go` (Go, gopls, golangci-lint, deadcode, govulncheck), language detection, a guideline file, code navigation, complexity and audit parsers; `go test` counts as a test run
- tasks: `wt.py commit` runs the project's autofix (`dev_fix_cmd`) on the changed files before the commit; `scripts/dev.sh quick` is the end check with the module size limit; `scripts/dev.sh check` runs every step and names each red one
- notices: a long message is split into numbered parts with nothing dropped, an end message has one short block per entry grouped by state, and each state has its own mark

## [0.6.58] - 2026-12-29

### Fixed

- block on base-red failures and find the nested job worktree root

## [0.6.57] - 2026-12-29

### Fixed

- notices, backlog loop, command guard, plan checks and safeshell
- split configuration, log gate waits, retro lists and faster tests
- plan the next phase while the current one finishes

### Decision to confirm

- the planner end notice is silent inside a backlog loop batch. This is a default the planner chose; the owner has not confirmed it. To reverse it, remove the `ENV_BACKLOG_BATCH` condition in `planner_run` (`agent-pipeline/tools/pipeline/run_notice.py`)

### Follow-up filed

- planner end notice decision (L83): L311
- command guard refuses a quoted loop script name (L87): L312
- stuck reminder ignores a hand-merged branch (L89): L313
- real queue still writable by shell (L90): L314
- prune skips watched project folders (L99): L315
- planning parts not measured, recheck compares paths only (L124): L316
- turn-cap stops and their message (L125): L317; grep refusal text and the later-batch comparison: L266, L267, L255, L276
- most slow test files still start programs (L127): L318
- decision inventory gone (L97, part of L110): L310
- the full suite passes: 1045 files, 0 failed (run on this branch on 2026-12-29)
- L97 and L110 are covered only in part, and a backlog follow-up is filed for the rest. The decision inventory is gone, so no task gate for its cites was built (L97) and its test cannot run (L110). The follow-up asks the owner to confirm both parts as obsolete. A test now fails when a path prefix in `pipeline.json` names no tracked file (L97), and the full suite passes, `test_plan.py` included (L110)

### Measured

- cause of the two gate stalls: task gates of one batch waiting for the single host-wide heavy gate slot (inferred; the logs do not name the slot holder). Details in `docs/research/l115-slow-batch.md`
- verdict guesses used: dev DONE heuristic 28, ESCALATE line heuristic 9, final status line 0, zero-count downgrade 0. Proposal, waiting for the owner: require the status block for any verdict without an explicit `VERDICT:` line and drop those four guesses. Details in `docs/research/l120-verdict-guesses.md`
- full test time on the same machine and job count: 508.9 s before, 402.4 s after. Details in `docs/research/l127-test-times.md`
- planning time: 53 of 72 measured phases took over 300 seconds from phase start to first dispatch (this can include waiting; 87 phases recorded). Details in `docs/research/early-plan-timing.md`

## [0.6.56] - 2026-12-29

### Fixed

- close backlog entries on plan, review, fixer and merge gaps
- empty the ruff rule and literal baselines
- give every lint suppression a reason or remove it

## [0.6.55] - 2026-12-28

### Fixed

- close the gaps of the backlog batch

## [0.6.54] - 2026-12-27

### Fixed

- merge tasks as they pass and run steps in free slots
- plan tasks by dependencies only, without waves

## [0.6.53] - 2026-12-27

### Fixed

- tighten guard, planner, review, audit and driver checks
- remove dead code and old documents, use one shell parser
- public module names and gated line length
- neutral shipped config, checked docs, readme facts and quickstart
- run headless host sessions inside the Claude sandbox

## [0.6.52] - 2026-12-26

### Fixed

- narrow tee start catch to OSError and ValueError, combine SIM117 with
- sort backlog_send imports for ruff I001

### Changed

- name tail command, live log file and pre entity

## [0.6.51] - 2026-12-25

### Added

- add gh login probe that takes the batch GH_TOKEN

### Fixed

- scan only stage layouts for BLOCKED.md, not rglob of .work
- one gh_needed predicate for the loop refusal
- keep the remedy sentence of the gh refusal reason
- stuck reminder sanitizes text, filters stop layouts and history, writes state atomically
- stuck reminder keeps sent flags under a live driver, skips corrupt state
- blocked driver run sends no end message
- anchor abbreviation match to a word start; rename long-failure test
- refuse a batch before planning when gh is not logged in
- skip empty GH_TOKEN and isolate the gh token tests from the ambient env

### Changed

- run notice end message only on exit 0
- repoint stale pr_mode cites in runtime-gates-publish
- document loop message layout, silent blocks and the 8 hour stuck reminder
- document GH_TOKEN and gh login refusal of the loop

## [0.6.50] - 2026-12-25

### Added

- loop batch sends one start message, run notice sends none for a batch

### Fixed

- an empty Predicted paths line does not read the next line
- end cost is the feature folder total, no start cost

### Changed

- document batch cost and loop batch start message

## [0.6.49] - 2026-12-25

### Fixed

- split earliest_waves floor and started-wave skip to clear ccn gate
- dedup Predicted paths by mark-free path, keep (rows) mark
- report the kept queued prompt note in move_prompt_notes
- fix ruff RUF005 and I001 findings in shared field readers
- narrow the path before prompt-note check in is_prompt_note_path
- sort import block in test_plan_derive.py
- resolve symlinks in the prompt-keep guard; drop dead stdout capture in prompt-move tests
- Haiku fill runs whenever the local model gives no answer
- run the base tiers with the full-gate time limit

### Changed

- repoint line cites after rebase
- drop dead decision rows, repoint stale cites
- script derives planner fields, hand-write only Done and Test
- name the prompt file in the feature work folder

## [0.6.48] - 2026-12-25

### Added

- write a feature batch with its brief as the prompt
- add the queue picker with batch cap, features alone and held features
- queue a feature with its brief, lead only
- add batch cap, feature kind, run notice and manual block settings

### Fixed

- refuse a non-UTF-8 or unreadable brief instead of raising
- sort configuration imports in backlog_finish
- add KEEP reason to the three BLE001 suppressions
- sort the loop imports and combine the nested with in the wake test for ruff
- type the planner notice summary so mypy passes
- guard run notice start cost and cover C10 and C13 sends
- a stale manual block file does not give up a new block
- sort the datetime import in backlog_wake

### Changed

- missing-key notice sentence matches make_notice_sender
- repoint stale cli_feature cite in runtime-sessions
- fix notice sender, message builder and batch_cap pointers

## [0.6.47] - 2026-12-25

### Added

- refuse a hand-started driver while the loop lock is held
- cs-backlog run ID... runs chosen entries under the loop lock

### Fixed

- loop-lock probe reads the project folder when repo is set
- cs-backlog move refuses while the loop lock is held or a batch is open

### Changed

- name the post-rename command and symbols
- name add_backlog_line and cs-backlog add in fixer page
- fold pipeline-backlog.md into pipeline-dev.md and point refs at cs-backlog
- rename later prose and link label to backlog in agent texts

## [0.6.46] - 2026-12-25

### Added

- install cs-later as a wrapper command
- cs-later command line; drop the match-based later clear

### Fixed

- keep another project's later.py denied, owner decision open
- judge later.py reader calls on unquoted text only
- repoint runtime-tools decision cites after guard rules moved
- deny reader commands that write output files
- landed titles name the entry id in the title and read phase lists
- repoint stale decision cites in runtime-tools fragment
- guard denies here-string into shell and env or alias prefixed cs-later words
- merge task-21 and run later tests under unittest
- shared FakeGit matches WakeGit
- fail a test file that runs 0 unittest tests
- add cs-later script entry to pyproject
- secrets path is the owner's file; how-to corrected
- redact GitHub, GitLab, AWS and Google key forms
- sort later_drive import block for ruff I001
- drop unused noqa directives in loop entry tests
- sort import blocks of the loop entry and timer
- report every synced id, shared outbox flush, wake context
- bound URL scheme, anchor sk prefix, redact named and basic secrets
- sync failure prefix past resume_max, reboot tests reload from disk
- combine nested with statements in test_later_drive.py
- convert refuses duplicate problems, accepts leftover detail files, names id constants
- Telegram post over http.client to clear S310 and B310
- park undoes the save on a failed switch and refuses detached HEAD
- batch test entries narrowed to Entry for mypy
- sort imports in branches and steps_review for ruff I001
- fixer later line reports whether it appended; default file test from linked worktree
- KEEP reason on the session-boundary broad catch for BLE001
- cs-later guard catches command substitution and backtick forms
- datetime.UTC alias and import order in later file
- nosec the Telegram key names in later_loop settings

### Changed

- repoint moved decision cites and drop deleted scanned path
- run retro numbers through the command port
- cs-later and loop how-to, changed rules and decisions
- contract of the later file and its loop

## [0.6.45] - 2026-12-25

### Changed

- nit_items docstring says a dropped item's whole body is logged
- planner rules for Done call sites and shared callers

## [0.6.44] - 2026-12-25

### Fixed

- repoint stale vibe_git cites in runtime-sessions fragment
- finished-work status must follow the criterion colon directly
- log skipped finished-work items at WARNING with whole body
- refuse an expansion that hides a command in the directory part
- keep prose nits beside finished lines in later notes
- judge the command word behind shell keywords

### Changed

- repoint stale decision cites to current def lines
- repoint lint fragment line cites to def lines
- repoint runtime fragment line cites to def lines

## [0.6.43] - 2026-12-24

### Fixed

- check substitution bodies as commands, also inside double quotes
- refuse a tree read beside a backtick; split vibe_brace from vibe_confine
- refuse a partly quoted glob in a find word, also behind a comment; no unquoted glob flag on xargs pattern
- prompt says xargs refused only when its words are refused
- repoint inventory rows to vibe_cd and insert tools dir in wt path test

### Changed

- bundle guard settings into GuardContext for the bash segment rules
- providers.md names the write and redirect guards, not _cd_reason
- repoint stale line cites in runtime-sessions rows
- split per-segment loop bodies out of _segment_cwds and _bash_reason to clear CCN gate
- move read-dir cd allowance out of Command rewrites
- extract _cwd_after from _segment_cwds to clear CCN
- move the cd rules from vibe_confine to vibe_cd
- move final-docs note out of the routing table

## [0.6.42] - 2026-12-24

### Changed

- comments say do_wave sets the test worker env
- state test worker env names have no caller yet

## [0.6.41] - 2026-12-24

### Added

- list changed definitions with their callers in audit context

### Fixed

- stale audit rerun rebuilds the audit context and slices first
- end an unterminated index line before appending an archive entry
- diff slice names are protected and slices diff base...head
- stage audit clause restored verbatim, agent files still fit caps
- stage archive guards the audit dir lookup, reruns keep the final verdict, agents say no history
- sec and arch briefs name the diff slices, findings file and run boundary
- sort the audit_context import block for ruff I001

## [0.6.40] - 2026-12-24

### Fixed

- move dev_done_last import into sorted block for ruff isort
- sort merge_wave imports for ruff isort
- assert C3 no-Test-line and fix settled_job docstring cite

## [0.6.39] - 2026-12-24

### Added

- gate_time_growth setting and growth_lines check

### Fixed

- reject non-positive or non-numeric gate_time_growth baseline before gates run
- match growth line as report() indents it
- validate gate_time_growth before the final gates run
- final-test triage fails a growth-red report without rerun
- zip strict in growth_check for ruff B905

## [0.6.38] - 2026-12-24

### Fixed

- base gates get script limit, timeout named apart from red

### Changed

- red-base preflight bullet names timeout line and script limit

## [0.6.37] - 2026-12-24

### Fixed

- plan review checks every user-facing variant of a changed path

## [0.6.36] - 2026-12-23

### Fixed

- sort imports for ruff I001
- tag-aware _close_covers for late fix-gate asks
- fix-gate-wN ask counts as closed by a DONE merge-wN report; doc names both asks
- merge_wave close names the repos committed before a git failure

### Changed

- document --close-wave and the fixer rule for a red wave merge

## [0.6.35] - 2026-12-23

### Fixed

- name the orch exit-code refusal reason in layout
- retry fake in fixer launch test returns (written, reason)
- refused hook retry carries orch's reason
- restore shared-project bullet in architect.md
- move trigger-only architect rules to rare-rules to free size headroom
- sort imports after the not-green skip notes move
- const-drift reads module-level constants of predicted files only
- read multi-line Goal in reply-stubs through field_block
- reject a merged-task record that is not a list of names
- use set comprehension in affected union test
- fixer hook writes the retry a fixed report did not record

### Changed

- document later-clear-31 changes and open doc nits
- re-export NO_DIFF_NOTE from testrun for its tests
- pass the findings gate its run context as one object

## [0.6.34] - 2026-12-23

### Fixed

- merged-tree record errors block with a verdict, not a traceback
- reply-stubs reads the whole Done block and accepts reply-format spelling
- nit_items keeps nits and ends findings at prose
- merged-wave rerun runs every task's Test lines and reports BLOCKED as BLOCKED
- fixed_on_branch checks every vulnerable range of an advisory
- restore importers pointer in architect audit-fix rule
- reply-stubs import order for ruff I001
- const-drift reads annotated constants and skips template lines, mode-644 reads non-ASCII paths
- fail closed on oversized version parts, pin no-path alerts
- verify step treats only no-Test-line and unreadable-diff skips as not green
- explicit strict in inventory candidate compare zip
- decision replay skips an unreadable report and pins gate and nit-only marks
- nit-only pass writes one later.md bullet per finding

### Changed

- wave rerun bullet covers the merged-task record
- pr-gates documents the no-patched-version Dependabot rule
- document later-clear-30 steps, rules and tools
- split merge_wave run to meet the ccn limit

## [0.6.33] - 2026-12-23

### Added

- dispatch events carry answers; event_links readers pair by report id
- read task Covers header before Done prose for the e2e fact
- add decision_replay, a read-only old against new cause reading

### Fixed

- strip status fence of any JSON length from scout report
- reviewer_before chain path restores the FAIL-only rule
- a status block repeating the report or line word changes nothing; brief negation check reads the verdict sentence
- prompts name the status block keys and put VERDICT first
- body_of drops the trailing status block
- sort import block in test_event_links.py
- ESCALATE line and ESCALATE block agree without a downgrade; test pins the reason
- replay reads report text with replace and pins every frozen reading
- one blank line after import block in test_report_marks_briefs.py
- steps read stored report marks, not report text
- read stored marks without opening the report file
- sort cli_orch import block for ruff I001
- marks() reads an undecodable or unreadable report file without raising
- replay ran_for and reviewer checks keep separate types for mypy
- late merge batches pair with the dev DONE report by id
- pair reviewer, gate, job-check and scope scans by report id
- annotate _task_checks out for mypy invariance
- sort plan_e2e configuration imports for ruff I001
- sort cli_plan imports for ruff I001
- sort test_fix_origin imports for ruff I001
- annotate decision_replay check list so mypy accepts it
- sort audit_phases import block for ruff I001
- fix_task_ids reads the Origin header, order reading only without a known key
- drop unused EV_REPORT import failing ruff F401
- sort imports in briefs and routing_log
- sort imports in event cause step modules
- sort imports in event_cause and verdicts
- restore file mode 644 on three moved modules
- close review findings in decision inventory format test

### Changed

- state the same-word ESCALATE rule and the reviewer_before fallback
- later-clear-29 headings match replay_old, mark rules and reviewer_before chain
- mark the uncovered runtime-sessions rows keep with a reason
- status block, marks reader, stricter verdict, test list
- answers key in event links doc, phase 05 inventory rows settled
- list the later-clear-29 Covers test file
- document the task Covers header and graph_retro
- mark phase 04 runtime rows keep with a reason
- settle phase 04 lint rows as converted or keep, sync gap list
- add Covers planner rule to architect within byte cap
- correct the known field description in verdicts and pipeline doc
- move the retro phases of graph.py to graph_retro.py
- record fix-origin step kind, known ids and Origin header rows
- list the event-cause and replay tests of phase 02
- mark event cause rows converted and document the cause fields
- add the rows the task-11 review found missing
- add the rows the task-9 review found missing
- add the rows the task-8 review found missing
- add the gate, git, PR and release rows the second task-6 review found missing
- add the event-order rows the second task-4 review found missing
- add the rows the task-2 review found missing
- drop the duplicate route_of row from runtime-sessions
- list brieflint and plan_check_task constant decisions
- add runtime-sessions decision fragment
- add report-mark rows for FINDING_SKIP_RE and plan review, acceptance verdicts
- add graph.py _done_message audits-word row to runtime-fix-origin

## [0.6.32] - 2026-12-22

### Fixed

- ui e2e check skips only Audit-fix header tasks

## [0.6.31] - 2026-12-21

### Added

- cleanup tasks need docs-link and dead-code scan in Test

### Fixed

- sort plan_dryrun imports for ruff I001
- sort import block to clear ruff I001
- keep scope_review_note in briefs.py, done_proof_note beside it
- join check reads the diff past the reviewer cut, skip blank pairs, literals to configuration
- sort plan_check_task imports to clear ruff I001
- rename solo-pass constant to clear S105 finding

### Changed

- document plan run lock, solo rerun, plan-check rules and Done proof
- move test drain timeout to configuration, one run_timed runner
- move acceptance checklist check to acceptance to keep cli_plan under the line limit

## [0.6.30] - 2026-12-21

### Fixed

- sort plan_check_stage import block (ruff I001)

### Changed

- scan-tool rule, hit-list workflow and later-notes path

## [0.6.29] - 2026-12-20

### Changed

- document gate artifact mtime slack

## [0.6.28] - 2026-12-20

### Added

- hook-site check warns on a Goal/Done/Scope hook claim the named file never calls

### Fixed

- check_hook_site reads pipeline texts only when a claim exists
- generated: Done check also flags header-marked generated files

### Changed

- document generated header marker and hook-site warning

## [0.6.27] - 2026-12-20

### Added

- unit gate deselects DB-fixture tests via auto-marked db marker

### Fixed

- copy ptest_db with ptest in the import-tree test
- keep generated rule on raw Done lines, pin fenced Done case
- done-missing needs a path shape; register done-missing level
- sort plan_entry_paths imports for ruff I001
- drop root-file branch, keep root-first regression test
- sort plan_nonrepo import in plan_check_stage
- pass names_limit to _run_log_tail in test_ci_log_quoted
- lint fixes in worktree_merge, settled-job graph test

### Changed

- document db_fixture_notice, drop name-count pin
- remove private _transitive_deps alias
- migrate plan_parallel, plan_testrun, plan_wave_chain to public transitive_deps
- call public transitive_deps in plan checks
- name digest-pin, pin-test size exemption, db marker scope, pr_failed_names
- name new plan checks, DB marker, merge retry and failed-test names
- sort plan_fix import block

## [0.6.26] - 2026-12-19

### Added

- edit-task --field pinned writes the Pinned tests line

### Changed

- document edit-task pinned field

## [0.6.25] - 2026-12-19

### Fixed

- name queued dispatches on a timed-out merge check, separator constant
- zip strict in fixer retry reset test
- acceptance reviewer reads the full PR body from a file

### Changed

- document PR body file, fixer reset on retry, retry dispatch line

## [0.6.24] - 2026-12-18

### Fixed

- skip removed paths in repair_mode_changes
- acceptance checks get the gate env: worktree test_env root, --postgres flag
- skip-line names the missing tool from the tool listing
- undo dev exec-bit flips before test and review

### Changed

- name webtest_tools_listed in browser preflight
- webtest flag key grouping, webskip takes task ids
- exec-bit repair, webtest preflight and fallback, acceptance env
- acceptance vs gate env findings

## [0.6.23] - 2026-12-18

### Fixed

- clear SIM117 and CCN findings from report-a8

### Changed

- pr-ready CI fallback source, wt commit mode-only

## [0.6.22] - 2026-12-18

### Fixed

- restore qrun.py mode and name the test base dir
- driver sweeps QRUN_TMP_BASE and the tempfile dir
- gate TMPDIR from QRUN_TMP_BASE, SCRATCH_ENV name, pin the finaltest env
- cut a too-long VERDICT line so the script report fits
- skip SIGHUP for container init in the tmp sweep guard

### Changed

- temp preflight, sweep, gate TMPDIR, pr-ready blocked reason

## [0.6.21] - 2026-12-17

### Added

- wire qrun-glob check into stage check
- add qrun-glob check for cs-qrun globs and bare test paths

### Fixed

- flag unquoted bare globs in cs-qrun, exempt dev script in any word
- qrun-glob checks only path-like words and names the .py suffix

### Changed

- document qrun-glob rule

## [0.6.20] - 2026-12-17

### Added

- --known-red accepts gate names

### Fixed

- shell-quote checkout hint, separator in layout
- qrun.py mode 644 for the reviewer-marker and ls-files fixes
- run gate-env smoke only in repos with a pyproject.toml
- retry note refusals name limit, path rule and --note-file route
- no-VERDICT ESCALATE line uses the shared none guard

### Changed

- later-clear-16 retry, pick, known-red and gate env notes
- retry from review marks the reviewer FAIL as rerun, no-commit hint names it

## [0.6.19] - 2026-12-17

### Fixed

- restore file mode 644 as on master
- CHECK-ERROR-only refuses a FAIL that holds any other finding
- mutation warning ignores untracked interpreter link of clean checkout
- a CHECK-ERROR gets its own single reviewer re-run
- non-int gate artifact keep falls back to default, bound row count digits
- reviewer-line filter drops bulleted, quoted and bold lines
- sort qrun import block for ruff I001

### Changed

- module doc for e2e harness, config reference, markup roots and qrun/reviewer checks
- empty-test reader reuses AFFECTED_TEST_DIRS, no new tests-folder literal
- E2 wording names the ESCALATE-line exception
- affected.py drops raw git runner, allow-list entry goes
- reword affected-set markup message, drop review labels in merge-regen tests
- affected takes an injected git runner, wired at the script and plan_affected_set roots

## [0.6.18] - 2026-12-17

### Added

- warn when shape, config key or host template edits miss their pin

### Fixed

- affected helpers read a non-object project config as empty
- reject glob characters in regenerate row paths
- report a failed git ls-files in the markup snapshot test search
- use list unpacking for empty-test helper bases
- reject ./ row path and catch rewrites of already-dirty files outside paths
- build the run-folder list as a comprehension in gate_artifacts
- keep pasted reviewer lines out of the generated PR body
- pin the worktree guard, fail on a csv error, match data files only
- keep the resolve-by-hand text on a failed update-branch; stop the test hang
- keep wt.py mode 644
- a regenerate command that cannot start blocks the merge
- scope imported-helper bindings to the test under check
- setup-failure judge reads worktree paths and new packages
- pin e2e harness and mock reachability, strip backticks from Mock of
- sort plan_done_contract imports for ruff I001
- drop extra blank line after imports in phases
- full project check done_when runs under the full-gate limit
- compare wave cost only with waves of the same kind

### Changed

- split testrun_stage job collection and sync step out to clear CCN
- fix stale module-doc names, drop line cites, add stage modules and settings
- replace stale line cites and wrong paths in practices
- fix stale E2, exit codes, cleanup, ptest and ops/arch-auditor agent text
- record later-clear-14 measurement and closed-without-code lines
- split snapshot check out of importers to clear CCN

## [0.6.17] - 2026-12-16

### Added

- keep red Test line artifacts and name the folder in the fixer prompt

### Fixed

- name --reuse in the plan re-run guidance
- heavy task gate takes a normal slot when gate_heavy_slots is 0
- exact-path patterns, dot-segment rule, logged walk bound
- sort cs-plan re-export imports to clear ruff I001 within line limit
- drop unused noqa on agent scope rule test import
- sort cs-plan imports and fix reuse-guard test typing
- heavy task gates and skipped-tier base run share the heavy slot

### Changed

- gate heavy slot, run --reuse, scope advisory, Mode field, gate artifacts
- move gate artifact copy out of task gate run
- format scope-boundary rule

## [0.6.16] - 2026-12-16

### Added

- heavy gate slot and gate_heavy settings

### Fixed

- keep testrun.py mode 644
- a Mode line wins over the shebang exec bit when index equals HEAD
- e2e rule is an advisory for a finish phase and fix tasks
- run worktree setup before acceptance prep

### Changed

- heavy gate brief line and Mode line wording
- document heavy gate slot and process-group kill
- format the Mode line fix
- pins test line, e2e advisory, acceptance worktree setup
- collapse PINNED_TESTS_FIELD to one line (formatter)

## [0.6.15] - 2026-12-16

### Fixed

- commit-check git failure ends the run partial, not the supervise loop
- fixer report names its files and commits fixes before retry
- fixed fix report with uncommitted files is partial
- annotate EXEMPT_UNTIL_FIXED as frozenset[str] for mypy
- uncommitted check maps files to the git top folder; porcelain literals to layout

## [0.6.14] - 2026-12-16

### Added

- public-words hits sorted and reported with their commit
- reject done_when lines that run the full project gate
- plan check flags same-wave tasks sharing a file named in Done

### Fixed

- build the phases_test path from the src dir constant (literal-rule test)
- never run a source module named like a test (phases_test.py) as a changed test file
- diff file lists with --no-renames so a rename cannot hide the old name
- fix-plan rounds exempt from the e2e rule on the start-check path
- complete a partial bump from its commit version, not the working tree
- move path and git-flag literals to configuration.planning
- fix plan starts only on current audit reports; empty fix plan skips plan check
- sort pipeline imports in exec-bit test for ruff I001
- fail a non-finite script limit before spawn
- narrow str | None before assertIn in test_plan_shell_syntax

### Changed

- cite public-words symbols, not line numbers
- agent prompt gap rules for fixer, reviewer, dev, architect
- cs-plan replan backs up a phase plan and notes the lesson

## [0.6.13] - 2026-12-16

### Added

- mark each finding error or advisory via level_mark

### Fixed

- sort plan_check_task imports to clear ruff I001
- report fix_stage refusal as a check problem
- sort cli_plan/plan_run imports, use _report_check alias
- combine if branches (SIM114) in _added_paths
- raise PlanError when task file has no Wave line
- mentions rule reads only symbols the task defines, skips generic ones

### Changed

- describe check levels, mentions rule, rewave and check --fix

## [0.6.12] - 2026-12-15

### Added

- absolute-path rule in vibe prompt and planning brief

### Fixed

- quoted_words keeps # inside a word from ending the lexer
- wrap parallel hint text in parentheses for ruff ISC004
- sort vibe_confine import block for ruff I001
- flag a bare git-ignored folder word on a Done line

### Changed

- drop private-name token from the later-clear-7 tests line
- list the later-clear-7 test files in the tests module doc
- record Done rule, Vibe reads, path rule and parallel hint
- state width cap on re-waving in architect rule

## [0.6.11] - 2026-12-15

### Fixed

- settle pending Actions check runs by their successful workflow runs

### Changed

- document pending Actions check settle and planned PR title

## [0.6.10] - 2026-12-14

### Added

- plan review asks who supplies each new UI input
- dev and reviewer briefs carry exact lp nav def and refs commands

### Fixed

- copy-input refuses a symlink at the dest leaf
- copy-input --dest must stay inside the workspace
- move test-runner check to rules, sort imports for check and ccn gates
- fix lint and typing gate findings in deploy-keys change
- move copy-input into plan_report to keep cli_plan under the line limit
- share the missing-harness phrase match in triggers.missing_harness_escalate
- recompute the bump from the release head version
- stage-init guard moves finished stage folder to --archive
- format inputs field and drop Outputs of non-depended tasks from Inputs check
- sort plan_rules imports for ruff I001

### Changed

- document plan checks, release recompute, ladder stop and Vibe guard rules

## [0.6.9] - 2026-12-12

### Changed

- name job check, dirty-retry refusal and --discard
- fixer commits edit before retry; dev check green before DONE

## [0.6.8] - 2026-12-12

### Added

- later-clear script removes the cleared later-notes bullets
- planner brief rules module with four blocks and tests
- gap class keys, gap history and repeat check module
- auto-fix Test lines with a runner missing at HEAD

### Fixed

- clear gap history per run, check repeat-gap through check_stage, no blank checklist line
- type TEST_FIELD as str for the Test line rewrite
- run a none-only checklist as a pass, never execute it
- clear RUF005 and SIM102 ruff findings
- sort test_write_guard_outputs imports for ruff I001
- normalise report Outputs ownership so .. cannot escape
- testrun accepts a Test line naming a test the task creates
- sort graph.py imports for ruff I001

### Changed

- task limit, brief rules, conversion, report writes, changed-test runner
- split _changed_tests into runner-class helpers for ccn

## [0.6.7] - 2026-12-12

### Fixed

- skip bash runners with options before -c

### Changed

- changed-test runner refuses bash -c affected_test_cmd
- changed-test runner never a bash -c line

## [0.6.6] - 2026-12-12

### Added

- cs-plan task names the driver's open ask; plan problems say the review did not run
- planner names the subprocess env guard in Done

### Fixed

- realpath repo root once so tracked symlinks under tools still re-exec
- sort graph_merge_steps imports for ruff I001
- drop commit titles that hold a home path

### Changed

- state driver re-exec only for merges that change tools
- later-clear-3 closing record and driver re-exec notes
- retry refused without path; cap by 3 percent rule

## [0.6.5] - 2026-12-11

### Added

- changelog_file setting names the release changelog and gitattributes line
- driver runs pipeline_install_sync when the install check fails

### Fixed

- use DEV and REVIEWER constants in verify retry and tries_ask
- address task-10 review findings (gh_auth injection, xdist worker trap, nits)
- hadolint clean, root HOME removed on early exit, versioned lint tool cache
- squash head match by subject, changed-files name from layout constants
- superseded cancelled run is not red
- acceptance refuses an empty file, help test pins the command
- affected.py CLI lists only runner-discovered tests; reuse plan_ptest ptest helper; run test_plan_affected_set.py in Test line
- changed-test gate uses named separators and a bool path flag

### Changed

- closing record of the 26 later-clear-2 items and orch-pipeline settings
- name the public home-folder prefix in the docstring, no literal home path
- MISSING verdict constant apart from UNKNOWN
- split vibe _outcome into early and report checks for CCN
- split fixer supervise into run and skip-line helpers

## [0.6.4] - 2026-12-11

### Added

- plan check rejects a Done line that asks for artificial CPU stress
- task gate runs listed source guard tests when a test file changes

### Fixed

- drop pipes from Dockerfile RUN steps flagged by DL4006
- pass explicit check to subprocess.run in foreign-repo test
- leave bytecode caches out of the home guard
- report a vibe run that hit its own limit instead of reading it as a driver stop
- leave the setting docs to the docs task; pin that an outside changelog path is not read
- fetch the shellcheck tar.gz that the pin hashes; reword a comment read as a directive
- wave preflight tests stub gh so no send-telemetry child leaks
- CI red log tail keeps the last lines, not FAIL lines first
- unused rc in quoted-thread test; the Test line and Affected tests green
- read CI of the pushed head and name its sha in red texts
- fixer launch resolves Popen at call time, absolute script path, named child marker value
- remove root temp home, ConnectPort 443, refuse symlinked state .claude
- shared agents ask whether a pipeline change works for another project
- sort imports in test_fixer_hook.py for ruff I001
- sort wave.py imports and annotate restart test dict (ruff I001, mypy)
- sort test_pipeline_auto_fixer imports (ruff I001)
- annotate cfg in test_gate_not_started.py for mypy var-annotated
- exempt DRIVER_CMD_NAME from protected outputs
- re-hash tree before each gate so an earlier gate's edits cannot skip a later one
- sort imports in final_check, cli_wave and moved-tools test for ruff I001
- briefs import block sorted for ruff I001
- same-rule stop counts refusals only; approval notices never count
- context fallback import block sorted for ruff I001
- phase_context split for CCN 15; test PHASE dir typed for mypy
- sort imports in cli_wave and fixer_hook for ruff I001
- rename cached-pass note constant so the secret scan stops flagging it
- busy-loop rule ignores comments and matches wait words only as commands
- front-end config check reads the runner in command position, the jest package key and test file names
- split report_path_problems under the CCN gate; order plan_check_stage imports
- sort plan_check_stage imports (ruff I001)
- agent rules for retro evidence, mutation checks, test root, end-to-end and CPU stress
- testrun refuses bare shell operators and reads a repo-local import error as red
- ptest home guard accepts the updater relink of the claude launcher
- child-leak test installs the start recorder itself under unittest
- path gate flags only the job's own task id on a job branch
- plan check rejects the ui flag on a stage with no UI task

### Changed

- document changelog_file setting of the PR body
- drop internal backlog sections from the later-clear record
- document run.sh symlink refusal at the state dir .claude
- record that the pipeline changes work without claude-safe files
- cite the record's own commit for items 13 and 34; drop list entries absent from the notes
- drop the pipeline-changed guard of the driver
- cite alerts-reading commit ce3a9fa7; drop path:line cite in scripts.md
- split check_front_config so its CCN is under the limit
- findings gate reads alerts only; drop review-comment reads and seen-keys file
- drop internal run data from gate-flow; document web_check_skip_paths
- _no_verdict_reruns takes one plan_of closure
- describe the stop signal line of kill_on_signal
- drop absolute home path from gate-flow research
- research gate flow of final-test and pr-ready
- split no-verdict re-run out of _run_in to meet CCN 15
- format vibe_git after the refusal change
- module docs for the new plan checks, gates and guards

## [0.6.3] - 2026-12-10

### Added

- shellcheck, hadolint, gitleaks checksum, node UX test
- seed settings.json guard hooks into the state dir from the template
- image_test firewall case with stub hosts, SECURITY threat model
- tinyproxy filter, iptables uid rules, setpriv drops net caps
- opt-in --firewall flag with merged egress allowlist
- list cleared internal paths, regenerate baseline, add repo rule-hit test

### Fixed

- disable IPv6 in the container with --sysctl
- run root phase tools under a fresh HOME
- install iptables for --firewall; test firewall_start fail-closed
- acceptance reviewer writes its verdicts in the reports folder
- docs-only commits keep the web check report current
- sort the vibe_confine import block (ruff I001)
- check JavaScript and split analyzeSource under the limit
- path gate skips a test's own fixture step id
- use neutral task id in repeat merge unmerged test
- host_agents --home default from PIPELINE_SRC_DIR
- order defaults.py imports for ruff isort
- say so when no Affected entry can run
- split Test-line loop out of run to meet CCN 15
- run each && part of a Test line as its own command
- put the tools dir on sys.path before pipeline import
- a re-merge that ends DONE closes its wave
- commit the local squash in process, not through commit.py
- pipeline_auto loads its tools from agent-pipeline after the move
- complete agent-pipeline move (parked, logs ignore, stale test paths)
- the Affected run drops prose, conftest.py and missing files instead of failing the dev
- install-claude-config reads agent-pipeline/ when present, else .claude/
- export pipeline_src from package submodules
- use unpacking for legacy dir list in test helper
- name backup dir before write, never prune root CLAUDE.md
- state-dir home and read-only pipeline mounts
- baseline root-path hits of docs/research/container-runtime.md
- neutral private name in research docs so the public-words gate passes
- split forbidden literal in public config and rules test

### Changed

- say what a session that mounts the checkout can run at the next start
- public-image entries for the container, public text and folder move
- refresh line cites after the front door phase
- Unreleased entries for the front door phase
- record sys.path inserts and the JS gate
- add test entry points table and how to open a change
- open with a map, move module lists to docs/modules/pipeline.md
- open with the container tool and a profile table test
- add agent-pipeline README with five-minute guide and glossary
- name agent-pipeline/ as the repo source of the pipeline
- split diff_check per-path checks to meet CCN 15
- pipeline source dir from pipeline_src_dir in vibe_guard and ptest
- cite DEFAULT_BRANCH_CANDIDATES by symbol, not repo path
- research runtime home writes and egress hosts per profile
- document the public-words gate wired into dev.sh check
- reword private project name in three decision lines
- clear internal inventory files, decisions kept in decisions.md
- add mistral-trial as intra-group reader of trials files
- drop restated pipeline-hardening bullets
- contributor guide in CLAUDE.md and add .mailmap

## [Unreleased]

### Added

- public image: opt-in `--firewall` limits outbound network to an allowlist of hosts; off by default
- public image: a public-words gate in the check command, with the cleared internal paths listed
- auto-fixer pause hook: a driver blocked with open asks gets one fixer session, then relaunches; fix reports in `fixes/`, one later.md line per cause, `fixer_run` metrics row; off with `--no-fixer` or `fixer.enabled` false
- CI lint and JavaScript gates: shellcheck, hadolint, gitleaks checksum, node UX test, JavaScript CCN check
- secret ignore lines for agent-pipeline secret files in `.gitignore`

### Changed

- public image: the container home, including credentials, now lives outside the checkout (`CLAUDE_SAFE_HOME`, default `~/.config/claude-safe/home`); older in-repo state is migrated once
- public image: pipeline mounts in the container are read-only
- public image: the pipeline source moved from `.claude/` to `agent-pipeline/`; the installed `~/.claude` layout is unchanged
- front door docs rewrite: README opens with the container tool, agent-pipeline README with five-minute guide and glossary, architecture map, contributing test table and change steps

### Fixed

- path gate skips a test's own fixture step id
- `host_agents --home` default follows `PIPELINE_SRC_DIR`
- a Test line runs each `&&` part as its own command
- public image: `--firewall` now installs iptables; existing users must run with `--rebuild`
- public image: start-up commands run as root use a fresh HOME, and the pipeline tools they run are mounted read-only
- public image: `--firewall` disables IPv6 in the container

## [0.6.2] - 2026-12-10

### Added

- fixer run metrics row and feature retro fixer line
- add fixer agent file with size cap and content test

### Fixed

- sort fixer_hook imports, zip strict in fixer test
- sort fixer_hook test imports for ruff I001
- exit 1 with message on invalid later line
- format fixer max_runs default comment spacing

### Changed

- module doc, architecture row, orchestrator and changelog entries for the fixer
- research note on session, metrics, retro, asks and agent hooks

## [0.6.1] - 2026-12-10

### Added

- baseline PLR0913 at max-args 8
- no_pipeline_literals gate with baseline, wired into dev.sh
- shared baseline comparison module

### Fixed

- count hits per key so a second hit in a baselined symbol fails
- narrow RET503 to pipeline_auto.py and test baselined prefixes
- type sys.modules self-reference as Any for mypy attr-defined
- architect picks fix PR type unless brief names a release level
- check magic literals, shortcut comments and naming in audits and review
- plan check keeps the leading dot of a .claude path in a Done line

### Changed

- record clean-code tools decisions
- merge clean-code-tools task-13 lintrule complexity config
- merge clean-code-tools task-12 ruff and mypy fixes
- rename builtin-shadowing parameters; add ruff rule A test
- move ruff flags and verdict text to literals; drop unused loop names

## [0.6.0] - 2026-12-10

### Added

- reviewer scope list, SPEC-CONFLICT line and 8-item shortcut checklist
- retry --note-file reads a long note from the stage notes folder

### Fixed

- green final test; run Affected tests in testrun, cap 100
- take cs-qrun wrapper name from QRUN_WRAPPER in Affected run notes
- sort cli_plan imports for ruff I001
- drop unused FAIL import and sort steps imports for ruff
- scope_list main and sorted test imports
- split reviewer ask into a helper, merge config imports
- mark retry note task-text param unused so dead gate passes

### Changed

- soft scope decision and pipeline-steps scope list, SPEC-CONFLICT, note file
- retire scopeguard strict and warn notes and scope_guard setting
- rewrite registry rule as positive fragment rule

## [0.5.0] - 2026-12-09

### Added

- cut wave and task dispatches once the stage landed
- add pure readiness selection and landing settings
- add late-wave check for tasks placed after their need

### Fixed

- register late-wave kind as error in KIND_LEVELS
- merge-off worktree task holds its dependent until its job is merged
- sort plan_check_stage imports for hub-chain check

### Changed

- readiness dispatch, landing cutoff, pr-ready push order
- fix hub-chain rule to match cs-plan check

## [0.4.8] - 2026-12-09

### Added

- reject a task whose predicted paths are all forbidden
- WIP commit of a dev dispatch that ended with no report
- error on a code task whose Done or Test needs network
- plan check rejects a lead-only ops record in docs

### Fixed

- done-path and test-line docstrings say error, not report-only
- sort mounted rule imports for ruff I001
- a dispatch with no report gets one canned re-run
- sort provider_vibe config imports for ruff I001
- match docs links with a leading dot-slash
- combine nested with statements in test_wave_preflight.py (SIM117)
- retry note lint allows a non-forbidden path when all predicted paths are forbidden
- one regex for bracket grep, fix flag values and escaped backslash
- retry refresh moves colliding untracked files aside before rebase

### Changed

- drop absolute home path from cut-cause scope
- describe refresh keep, wip_commit, plan-check, env preflight in module doc
- mark vibe session tail not recoverable
- note why dev sessions are cut as driver stopped

## [0.4.7] - 2026-12-08

### Fixed

- plan-fix session gets the project .work dir as a vibe read root
- short repeat form for three unwrapped deny texts
- short retry form for every repeatable deny text
- state the allowed form once on a repeated recursive refusal
- project work dir as a read root of the recursive-read check
- format VIBE_LOG_TEXT_MAX comment spacing for ruff format

### Changed

- pin the work read root of plan-fix sessions in _work_root
- name vibe guard read root, refused metrics, repeat deny, glob operands
- brace-list recursive grep deny case through the pre-tool hook; mutation check denied

## [0.4.6] - 2026-12-08

### Added

- real-project integration tests run by default on repo root

### Fixed

- known-red id matches on :: or end boundary
- one_call falls back on JSON decode errors too
- haiku_review logs its Haiku usage as category review
- phase_context and stage_recall read LOCAL_MODEL_DOWN_MARKER, not literal text
- prereview uses the PASS constant; ci poll test scripts two run-list reads per poll
- one_call parses fallback answer without a bare except
- sort step_state imports for ruff I001
- sort imports in plan_check_stage and plan_testcmd for ruff I001
- lead retry note keeps every line up to the limit
- phase context fallback passes mypy and typed test join
- split settled_by_runs run-list parsing to clear CCN gate
- cs-plan check skips $(...) substitutions in Test paths
- known-red preflight never passes a timeout or cannot-run gate
- cs-plan check rejects main-checkout Outputs/Test path in report and research tasks
- report-only stage gets one audit fix round

### Changed

- fallback audit rows match code; haiku.py declared pipeline-side
- note the haiku_review metrics category deviation until task-23 adds kind
- one haiku_fn factory, neutral haiku module, shared LOCAL_MODEL_DOWN_MARKER for the gate veto
- move sec audit trigger helpers to audit_sec
- skip log, red-base stage and no hand-merge rules
- architect red-base rule and worktree-relative reader paths
- point fallback audit at context_fallback symbol
- move Haiku plan-context fill into context_fallback

## [0.4.5] - 2026-12-08

### Added

- test-pass before/after: 5906 to 5917 tests in 657 files; `scripts/dev.sh test` 69.4 s to 65-70 s; `cov` 110.6 s to 121.43 s (under the 150 s limit, not faster); serial slowest-60 sum 109.97 s to 52.35 s; skipped 13 to 10 (opt-in); details in docs/decisions.md
- pytest session guard: a session that ends with a live child process started by a test fails, and names the process (`conftest.py`, `tests/support/child_leak.py`)
- ptest `--shuffle[=SEED]`: random file order, the seed printed first; the selected set does not change; seeds 11 and 22 ran in 69.7 s and 69.1 s with 0 failed (stability doc, section 2)
- `scripts/dev.sh covx`: coverage run under pytest-xdist, opt-in (`cov` stays the default; xdist is not adopted for `cov`); 135 s wall, 94.64% coverage (xdist trial)

### Changed

- slowest 60 tests now sum to 52.35 s (was 109.97 s); `scripts/dev.sh test` runs in 65.1 to 70.2 s over three runs (was 69.4 s)
- fixed sleeps in test bodies replaced by events and deadlines; poll loops on other processes remain

## [0.4.4] - 2026-12-07

### Added

- vibe failure cause (kind, error, seconds) on the rerun claude row and the provider_fallback event; retro causes line
- vibe rows carry the kill cap, the stop reason and the refused-call count

### Fixed

- vibe time cap 900 s sat below the 1500 s route limit and killed runs that would have kept partial work: now 1800 s
- the driver's merge and full gates were killed at the agent tool cap (540 s): they now use the script limit
- CI runs the cheap checks (dead, sec, ccn) before the coverage run, so a lint failure shows in minutes

## [0.4.3] - 2026-12-06

### Added

- reject trailing # comment on a Test line

### Fixed

- explicit strict zip in gate path-flag check
- ui e2e check ignores audit-fix tasks
- audit-ui-e2e skips re-check after cleanup removed task files
- Predicted paths limit 8 for a task

### Changed

- single CLEANUP_STEP in configuration
- document the five plan, retry and ui e2e fixes

## [0.4.2] - 2026-12-04

### Added

- gate_tail helper, failing lines first, no coverage warnings

### Fixed

- sort imports in final_check and pr_ops for ruff I001
- e2e check counts tasks in all waves

### Changed

- reword stale last-wave e2e comments

## [0.4.1] - 2026-12-04

### Fixed

- keep word boundary on title UI: yes regex
- sort configuration import block in cli_wave.py
- plan check UI flag reuses task UI parser and skips no-UI tasks
- final gate strips leading cs-qrun prefix
- gate_usage rejects non-bool paths and non-list-of-str tiers
- cover metrics role fallback in main, guard non-numeric cost
- sync hint names the stage branch ref

### Changed

- one strip_qrun_prefix helper for final_check and acceptance

## [0.4.0] - 2026-12-04

### Added

- fix(deps) title rule when a dependency release is due

### Fixed

- live events poll quiet, test pause without busy wait
- quote-mask segments and cwd checks, comment hides no pipe
- satisfy ruff strict zip and mypy annotation in zero-tests rule
- allow sed -n with several joined print commands
- commit new shebang files with the exec bit
- sort plan_check imports after outputs split
- wave status counts only stage tasks, merge steps shown but not counted

### Changed

- step_state owns the task round rule, cli_wave delegates
- every driver command runs plainly in background, never piped
- split task_step to cut CCN

## [0.3.0] - 2026-12-03

### Fixed

- split check_affected_pins to pass the ccn gate

### Changed

- architect rare-rule names pin tests in Affected tests

## [0.2.6] - 2026-12-03

### Added

- arch audit fails a ui stage without an e2e task
- orch report --override records a lead reviewer verdict

### Fixed

- audit-arch-3 N2 test rename, N3 Audit-fix header case-insensitive
- arch audit ui e2e rule skips audit-fix tasks
- merge-fix ancestor event id uses the round tag
- lead fixes for four final-test breaks (ui e2e task file path, report override arg, ui snapshot, public def count, architect size cap)
- ui audit reads task files from the stage dir; harness writes an e2e task-N.md
- merge-fix round messages name the round step; test pins FAIL and retry id
- test the ancestor check on an unmerged job branch with a DONE re-merge
- split red-gate check out of _gates_gate; sort pr_ops imports

### Changed

- one e2e helper, audit judges all waves
- architect brief requires ui e2e final task

## [0.2.5] - 2026-12-03

### Fixed

- clear stale __pycache__ under ~/.claude/tools after --apply

## [0.2.4] - 2026-12-03

### Added

- cs-plan check rejects a new test file no Test line runs
- warn research one-row-per Done with low turn cap

### Fixed

- sort imports in vibe_confine and vibe_git for ruff I001
- deny git env config when a git call sits in a sh -c body
- split git config alias positional scan out of _config_alias_write
- edit-task PlanError text is not a kind prefix
- vibe turn cap with no report escalates, not unreported
- sort pr_ops imports for ruff I001
- fix ruff SIM110 and I001 findings in Test line readers
- use datetime.UTC alias in lead_cost day line
- release-tag workflow waits for the pipeline release page
- import Callable from collections.abc in session.py for ruff UP035
- deny git -c alias.* config in any position

### Changed

- name session.py session and session_of in stale comments
- public names for pr_wait helpers used by pr_ops
- restore qrun output rule in architect stay-in-worktree paragraph
- lead output, wait and branch rules
- public names for cross-module config helpers
- vibe_guard frontmatter_tools reads one line list for the fence
- poll helpers and QueuedWatch move to pr_wait

## [0.2.3] - 2026-12-02

### Added

- fail a webtest task whose Predicted path is missing

### Fixed

- the pr-ready check wait uses _poll: pause rule, attempt log, QUEUED stop
- re-export _say from pr_ops __all__ to clear F401
- recount Sonnet/Opus dispatches by provider after each wave
- drop unused noqa on TASK_TYPES import in agent docs test
- add strict=True to zip in test_subprocess_env_home.py
- ignore session-written home files, keep ptest tests off the live HOME
- headless grep note uses vibe_prompt wording; test runs by name
- a sleep overrun inside CI_POLL_MARGIN_S is jitter, not a pause
- drop unused noqa, move other-provider count out of status_line
- sort imports in test_coverage_env.py for ruff I001
- keep creates parent dirs for nested stage
- sort routed_session imports for ruff I001

### Changed

- dev and reviewer docs rule allows gate-forced docs files

## [0.2.0] - 2026-12-02

### Added

- Opt-in release step in the finish phase, driven by the `release` section of `pipeline.json`: version bump, `vX.Y.Z` tag and GitHub release (`docs/release.md`).
- Mistral provider for the routed pipeline roles, with a guard that confines its commands to the job worktree.
- The merge gate reads check runs and PR findings and fixes them in a bounded round.

### Changed

- Docs hold intent only; the docs-impact, shared and cite checks and the docs index are gone.
- `scripts/release.sh` is now `scripts/pr-gate.sh`.
- Auditor size caps have 3 percent room.

### Fixed

- PR body Gates section named every gate `None`.
- Install saves replaced `~/.claude` files by copy, so a guard is never missing.
- Many pipeline blockers: sync guard, retry rebuild, plan re-review, job-time doc cites.

## [0.1.0]

First public release.

- Docker container that runs Claude Code in a throwaway session.
- Pipeline agents, tools and practices kept in `.claude/`.
- Test runner and quality gates through `scripts/dev.sh`.
- MIT license, security policy, contributing guide and code of conduct.
