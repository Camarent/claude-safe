# Pipeline hardening decisions

One section per problem of the stage.

## Problem 1

Reason: Gate lists derive from the CI workflow and `ci-drift` is an error, so the stage gates run what CI runs (ccn, bandit, format check, cov, markers). Tests needing a binary skip with a reason; CI records the binary.

## Problem 2

Reason: A guard in ptest records the main checkout branch before and after a run. The driver restores the branch, logs once and does not block the merge.

## Problem 3

Reason: The `write_guard` PreToolUse hook denies a Write/Edit to a main-checkout path while the guard env is set for the session. The dev session's cwd is its job worktree (see Problem 15).

## Problem 4

Reason: `flags: docs` with no docs root is reported at plan time. A retry conflict is recorded as a blocked step with the conflict text (`agent-pipeline/tools/pipeline/cli_orch.py:463`).

## Problem 5

Reason: `cs-plan check` rejects a done_when line that is neither a runnable command nor `MANUAL:`. A reviewer agent checks each MANUAL item and writes one verdict line each.

## Problem 6

Reason: The acceptance run keeps the failing test log in the stage reports folder. `test_driver_script.py` no longer depends on the environment.

## Problem 7

Reason: `test_lsp_e2e.py` was retired (it failed in the pr-ready gate under load and passed alone). The fake-server tests `test_lsp_pool.py`, `test_lsp_sync.py`, `test_lsp_offline.py` and `test_codesrv_nav.py` cover most of it; gaps are listed in `.notes/later.md`.

## Problem 8

Reason: `master-merged` polls CI with named timeout and interval settings and merges on green. It blocks only on red or timeout.

## Problem 9

Reason: `orch.py retry --verify` runs the Test and Done checks on the existing job commit and writes the report. No dev run happens.

## Problem 10

Reason: The architect step fills `Affected tests:` from the importers of the planned paths. The plan reviewer checks it.

## Problem 11

Reason: The task brief includes the import header of the sibling test file named in `Pattern:`, so new tests do not fail on a missing `sys.path` line.

## Problem 12

Reason: A cleanup step in the finish phase removes merged or gone job worktrees and run temp dirs. A list-only `--dry-run` mode changes nothing.

## Problem 13

Reason: `scripts/sync-claude-config.sh` syncs `~/.claude` in one command. It is a dry run by default (lists the files it would overwrite, writes nothing); `--apply` writes. It refuses while a driver is mid-step and never runs `host_agents.py --apply`.

## Problem 14

Reason: main-dirt (a dev's write into the main checkout) is BLOCKED, not FAIL, because the dev cannot fix it from its worktree and a FAIL retry would only repeat the write. The driver names the paths, deletes nothing and clears by itself once the paths are gone; the lead decides after `git -C <main> status` and runs `orch.py retry`.

## Problem 15

Reason: A dev agent runs with cwd = its job worktree, so its edits land in the tree it reviews. The main checkout and the scratch folder are added with `--add-dir`; reviewer and read-only roles keep the project cwd. The `write_guard` hook (`cs-write-guard`) reads the five `PIPELINE_GUARD_*` env names, and every denied write is recorded in the guard log, which is how attribution is checked.

## Pipeline tuning

Owner decisions (from the stage request):

- Gates: `cov` replaces `test`. Reason: `cov` runs the same tests with coverage, so one gate less; a failing test makes `cov` exit non-zero (task-2).
- Haiku rework first: after a Haiku review FAIL, a Haiku rework runs before Sonnet. Reason: cheaper; the reviewer still checks the same lines (task-14).
- Docs-only diffs skip the task gate only. Reason: merge gate and CI still check them (task-17).
- Opus and Fable stay out of the dev, review and rework paths. Reason: owner cost decision (task-14, task-24).

Stage decisions, one per task. Reason = the report item it fixes.

- task-1: every new named setting lives in `configuration/tuning.py`. Reason: one owner for settings (no literals).
- task-2: separate `test` gate dropped; `cov` must fail on a failing test; `dev.sh sync` refuses a symlinked `.uv`. Reason: time 6, stability 11.
- task-3: review_guard allows the report file by main path; shared denial log helper. Reason: stability 5, 9.
- task-4: cmd_guard `cd_git_why` fixes; deny rows go to the denial log. Reason: stability 9, 10.
- task-5: claude.py SIGHUP kills sessions; a stopped child is no report; pgid file. Reason: stability 3a, 3c.
- task-6: cli_orch auto retry ignores rc=-N reasons; one shared unreported helper. Reason: stability 3b, 20.
- task-7: cli_wave stale re-run limit from setting; kill live pgid before re-run; squash-residue reset. Reason: stability 3c, 3d, 7, 20.
- task-8: temp leaks: cleanup prunes merged `job/*` branches, `qrun-tmp-*`, `ptest-*`; qrun log cap 100. Reason: stability 12a, 14 (qrun log cap, `qrun-tmp-*` and `ptest-*` prune only; LSP script part dropped), time 13.
- task-9: skip generated-index regeneration in parallel waves; log seconds per worktree_setup command. Reason: stability 4, time 8.
- task-10: ptest branch guard compares non-job branches only; test base asserts refs unchanged. Reason: stability 12b, 13.
- task-11: zero-count ESCALATE with no security keyword is PASS with notes. Reason: stability 15.
- task-12: env failures classified; worktree_setup reruns once before asking. Reason: stability 1, 16.
- task-13: dev BLOCKED with committed work and an env/test reason runs the verify path. Reason: stability 2.
- task-14: rework ladder: Haiku rework first, Sonnet only after it fails; the complexity review route starts on Haiku. Reason: tokens 3, 5.
- task-15: final-test FAIL reruns failing files alone, then on the preflight head. Reason: stability 6.
- retro-m25-followup2 task-2: a red whose failing test files pass on one alone rerun is a flake, not a red: the final-test triage (preflight head too: a red base that passes alone) and the pr-ready gates (`pr_ops._settles_alone`) count it green and log it with `gate_record.record(kind=GATE_KIND_FLAKE)` (`flake_count`; never a pass). A red still red alone keeps the fix plan / the Blocked. Reason: each flake blocked a real run.
- task-16: third round of a repeating docs-only finding becomes a script step; auditor retry is the default. Reason: stability 16, time 11.
- task-17: task gate skips docs-only diffs; linkguard flags line-number cites. Reason: time 3, 4.
- task-18: merge dedup by tree hash; red after clean merge goes to the task dev; merger gets conflicted hunks. Reason: time 2, 9, tokens 14.
- task-19: briefs: slice cap 3000 with Pattern; verbatim findings; reviewer gets diff and green gate inline. Reason: time 4, tokens 8, 11, 12.
- task-20: agent files split; dev batches reads; reviewer PASS report is counts only. Reason: tokens 2, 4, 9; time 5.
- task-21: cs-plan batch: several tasks in one call. Reason: tokens 7.
- task-22: plan_check errors when the Goal asks for a file or function that already exists. Reason: stability 8.
- task-23: BASE_FLAGS adds `--disable-slash-commands --strict-mcp-config --exclude-dynamic-system-prompt-sections`. Reason: tokens 1.
- task-24: ready steps ordered by model; audits run together on the first pass; retro-digest after PR ready. Reason: time 10, tokens 10.
- task-25: audit and plan-fix briefs slice to the block paths; 1 KB digest for fix architects. Reason: tokens 6, 13.
- task-26: guidelines digest of 60 lines for the changed file types. Reason: tokens 15.
- task-27: CI poll every 10 s with one log line per poll; `statusCheckRollup` used only in `_sweep`. Reason: time 12 (poll part), stability 17 (poll log line part only); also the guard test that stability 18 suggests (item 18 itself is dropped, see the map).
- task-28: `wt.py merge` honours the driver lock by owner pid. Reason: stability 22.
- task-29: post-exit summary script for the lead. Reason: stability 23.
- task-30: this section, `test_image_files.py`, image suite run by the lead.

Item map. Report, item, task id or drop reason:

| report | item | task |
|---|---|---|
| stability | 1 | task-12 |
| stability | 2 | task-13 |
| stability | 3 (3a-3d) | task-5, task-6, task-7 |
| stability | 4 | task-9 |
| stability | 5 | task-3 |
| stability | 6 | task-15 |
| stability | 7 | task-7 |
| stability | 8 | task-22 |
| stability | 9 | task-3, task-4 |
| stability | 10 | task-4 |
| stability | 11 | task-2 |
| stability | 12 (12a, 12b) | task-8, task-10 |
| stability | 13 | task-10 |
| stability | 14 | task-8 (qrun log cap, `qrun-tmp-*`, `ptest-*` prune); LSP script part dropped: the script is untracked `.work` scratch, its ptest dirs are pruned by task-8 |
| stability | 15 | task-11 |
| stability | 16 | task-12, task-16 |
| stability | 17 | task-27 (log line per CI poll); gitleaks ignore and live-run parts dropped: they need a live CI run |
| stability | 18 | dropped: `gh` token cannot read check runs is known and handled in code (`pr_ops._sweep` falls back to workflow runs); out of scope as "known, handled". task-27 adds only the suggested guard test |
| stability | 19 | dropped: local model never answers, the gate judge is inert; the request puts the inert local gate judge out of scope |
| stability | 20 | task-6, task-7 |
| stability | 21 | dropped: manual `retry --from review` role write is known and already fixed in hardening phase 03 (`cli_orch.cmd_reset` writes `role: reviewer`); listed only as closed |
| stability | 22 | task-28 |
| stability | 23 | task-29 |
| time | 1 | dropped: project-specific (other repo, check-all.sh) |
| time | 2 | task-18 |
| time | 3 | task-17 |
| time | 4 | task-17, task-19 |
| time | 5 | task-20 |
| time | 6 | task-2 |
| time | 7 | dropped: project-specific |
| time | 8 | dropped: project-specific; only setup timing kept in task-9 |
| time | 9 | task-18 |
| time | 10 | task-24 |
| time | 11 | task-16 |
| time | 12 | dropped: concurrency (project-specific ci.yml; image jobs must finish); CI poll part in task-27 |
| time | 13 | task-8 |
| tokens | 1 | task-23 |
| tokens | 2 | task-20 |
| tokens | 3 | task-14 |
| tokens | 4 | task-20 |
| tokens | 5 | task-14 |
| tokens | 6 | task-25 |
| tokens | 7 | task-21 |
| tokens | 8 | task-19 |
| tokens | 9 | task-20 |
| tokens | 10 | task-24 |
| tokens | 11 | task-19 |
| tokens | 12 | task-19 |
| tokens | 13 | task-25 |
| tokens | 14 | task-18 (merger hunks) |
| tokens | 15 | task-26 |

## Stage pipeline-pr-ready (2026-11-23)

Owner decisions per task. Reason = the report item it fixes.

- task-1 to task-12: the pr-ready CI-line rules are one list. Lines that need a GitHub-only variable (`RUNNER_*`, `GITHUB_*`), a secret or a `${{ }}` expression, and bare shell settings (`set ...`, `cd X`, `export X`, `VAR=value`) are never run locally. The same list feeds drift and `ci_commands`. Source: `agent-pipeline/tools/pipeline/configuration/pr_gates.py:14`, `agent-pipeline/tools/pipeline/ci_drift.py:3`.
- Hint instead of auto-skip: a red CI-only line gets a `ci_drift_ignore` hint with its leading words; the pipeline never skips it on its own. Source: `agent-pipeline/tools/pipeline/pr_ops.py:252`.
- Environment-only wording: the pr-ready report words a CI-only red as environment-only, not as a code fault.
- `ci_clean`: snapshots the worktree, removes only the untracked files that are new since the snapshot, and never runs `git clean`. It also removes a stray `requirements-ci.txt`. Reason: no loss of owner files.
- Stub reviewer report: a reviewer report that is only a stub counts as unclear. The driver runs one automatic Haiku re-run before it asks the owner.
- Cite check: runs inside `testrun.py` after the Test lines are green. A wrong `path:line` cite is FAIL. The `cite_check` key in `pipeline.json` is the switch; default on. Source: `agent-pipeline/tools/testrun.py:176`, `agent-pipeline/tools/pipeline/configuration/cite_check.py:29`.
- Job-time doc cite check: runs in `testrun.py` after the cite check. Every `path:line` cite of a doc the job diff changes is read whole; an unchanged doc is checked only for the cites that name a path the diff changes. A cite that does not hold is FAIL. `doc_cites_job` in pipeline.json is the switch, default on. Source: `agent-pipeline/tools/pipeline/doc_cites_job.py`.
- Docs impact: runs in `testrun.py` after the cite check. A file the job diff changes, or a top-level def or class it changes (column-0 line or hunk context; indented methods and names under 3 characters are not read), that a doc cites fails the task unless that doc is changed too. A doc cites a file by its word-bounded path or by a `path:line` cite, a def by its name in backticks. `docs_impact_gate` in pipeline.json is the switch, default on; `docs_impact_exempt` lists the globs never flagged, default `docs/INDEX.md`, `docs/decisions.md`, `docs/retro-lessons.md`. Source: `agent-pipeline/tools/testrun.py:200`, `agent-pipeline/tools/pipeline/docs_impact.py:72`.
- Empty-test check: runs in `testrun.py` after the docs impact check, on the test files the job diff changes (`empty_test_file_re`: `test_*.py`, `*_test.py`). `pipeline/empty_tests.py` (ast) reports each test function whose whole subtree, nested defs included, holds no assert statement, no call named `assert*` or `_assert*` (assertRaises, assert_called_once, helpers), no `raises` or `fail` call. A test with no assertion carries `empty_test_marker` (default `# noassert:`) plus a reason on its def line or the line above. A syntax error is no finding. Switch `empty_test_gate` in pipeline.json; a diff that cannot be read is a skip note, never a FAIL.
- `INDEX.md` reviewer/dev rule: the reviewer and dev briefs follow the `INDEX.md` rule. `docs/INDEX.md` itself is regenerated by the lead.
- Skip-gate warning and marker rule: a gate that skips a test is warned about. Opt-in tests use a registered marker that the conftest deselects; `skipif` and `pytest.skip` are not used. Reason: `cs-qrun` exits 3 on any skipped test.
- Retry-note rule: a retry note names the file, the line and the replacement text (task-12; `cli_orch.py`, `ORCHESTRATOR.md`).
- Orphan job branch prune: branch-cleanup (phase `branch-cleanup`, `agent-pipeline/tools/pipeline/phases.py:230`, `pr_ops._cleanup` in `agent-pipeline/tools/pipeline/pr_ops.py:644`) deletes merged orphan `job/*` branches itself. Unmerged ones are kept and named in the step note and by `cleanup.py` main.
- `ci_drift_ignore` is described in `agent-pipeline/practices/orch-pipeline.md` (CI drift warning). The cite check and its `cite_check` switch are described there too.
- main-dirt: dirt in the main checkout ends the step BLOCKED, not FAIL. Reason: the cause is outside the job (a file the lead or another process left), no dev retry can fix it, and a FAIL would burn the retry ladder; BLOCKED waits for the lead, auto-clears when the dirt is gone, and the driver never deletes user files.

## Stage pipeline-fixes

- task-10: public docs and CI reads are documented in `practices/pipeline-dev.md` and `ORCHESTRATOR.md`. `public_forbidden_words` is a per-project list; an empty list or a private repo skips the scan, so it never fails on private docs. Source: `agent-pipeline/tools/pipeline/configuration/public.py:3`, `agent-pipeline/tools/ops_steps.py:170`.

## Stage packaging-safety

Owner decisions for the packaging and safety task (task-9). Reason = the report item it fixes.

- `settings.json allows` keeps `git add`, `git commit` and `git merge`. The pipeline needs them to commit job work and merge stage branches. No change to `agent-pipeline/settings.json`. Source: the allow list in `agent-pipeline/settings.json`.
- Pins policy: the base image pins its Node base by digest (`FROM ...@sha256:` in `Dockerfile`). Extra tools are pinned and vetted in `agent-pipeline/EXTRA-TOOLS.md`. A new unpinned image or tool is a review item.
- Token opt-in: host tokens are not forwarded by default. `--with-gh-token` and `--with-cloudflare-token` in `run.sh` forward one token each, for the session only. Reason: a forwarded token is readable by anything in the session.
- Auto mode is opt-in by script: `scripts/pipeline_auto.py` starts a stage in auto permission mode (`PERMISSION_MODE_AUTO`). The default run keeps the allowlist prompt. Reason: auto mode removes the prompt, so it needs a deliberate start.
- Packaging: `package = false` in `pyproject.toml`. The supported install is the `agent-pipeline/bin` wrappers on PATH; the project metadata documents the entry points only. Reason: the tools have no runtime dependencies and the wrappers are the install path.

## E1 dispatch and old logs

Reason: the model route is one rule now: a Sonnet dev or reviewer needs an E1 event, logged as `E1(a|b|c)` (`pipeline/e1.py`). Old logs with a ccn or extra-round why still parse: the task state reads the why as text and no parser drops it. A running stage whose task sits on Sonnet without an E1 event gets Haiku at its next dispatch, because the model is read from the events, not from a flag. Reason for the change: owner cost decision, fewer Sonnet dispatches.

## Strict typing: disallow_untyped_defs (task-13)

Reason: the modules below have every def annotated, so mypy runs them with `disallow_untyped_defs = true` and `disallow_incomplete_defs = true` (the `[[tool.mypy.overrides]]` block in `pyproject.toml`). Found by running mypy with that flag and keeping the modules with no error line; no source was edited for this. Other modules stay on the looser default until their defs are annotated.

Modules (24, `pipeline` package):

- `pipeline`, `pipeline.agents`, `pipeline.plan_review`, `pipeline.run`, `pipeline.steps_docfix`, `pipeline.verify_retry`, `pipeline.webskip`, `pipeline.worktrees`
- `pipeline.configuration`, `pipeline.configuration.ci_poll`, `pipeline.configuration.cite_check`, `pipeline.configuration.cleanup`, `pipeline.configuration.defaults`, `pipeline.configuration.env`, `pipeline.configuration.errors`, `pipeline.configuration.layout`, `pipeline.configuration.limits`, `pipeline.configuration.planning`, `pipeline.configuration.pr_gates`, `pipeline.configuration.public`, `pipeline.configuration.qrun`, `pipeline.configuration.serve`, `pipeline.configuration.tuning`, `pipeline.configuration.verdicts`

## Plan checks and brief rules (phase 01-small-fixes)

Reason: the small pipeline fixes of this phase, each named by its behaviour. Fix-gate route: a fix-gate dev that ends BLOCKED, or whose re-merge FAILs, is a Sonnet dev only through E1(d) (`pipeline/e1.py`). Plan check `qrun-op:`: a `Test:` line with a shell operator right after `cs-qrun --` fails `cs-plan check`, because cs-qrun runs a program, not a shell. Plan check `pins:`: a task that edits a data or setting file a test pins must list that test. Plan check `docs-count:`: a docs task that asks a hand-written doc for a machine count or a line reference gets this warning; the generated docs index holds those. The cite check skips the line checks of a file that the task splits, and its failure note names full paths. The reviewer brief treats the generated INDEX.md diff from the commit as expected, never a finding. Brief notes: dev never cites line numbers of a file it splits or moves code out of (cites the symbol); the lizard note (split the function, do not raise a limit); the ci_drift_ignore note (change only that list in pipeline.json); the public-words note (old hits in the baseline are skipped and counted once); the merger takes an add/add conflict on `__init__.py` as a merge step. Reason for the change: fewer Sonnet dispatches, fewer false cite and reviewer findings, and plans that fail early instead of at dispatch.

## Task kinds, output rule and ops preflight (phase 02-task-kinds)

Reason: the three decisions of this phase, each named by its behaviour.

- D1 research task kind: `Type: research` is a read-only question. A scout on Haiku answers it, one tracked `Outputs:` file holds the answer, and a later task consumes that file. Mechanism: `research` is in `TASK_TYPES` and `task_outputs` reads the path (`pipeline/plan_files.py`); the plan check is `pipeline/plan_research.py` (prefix `research:`); the commit is `research_apply.py`; the steps are `_next_research` in `pipeline/steps.py`. Reason: the answer is a reviewed, committed file, not chat text lost when the run ends.
- D2 tracked-only outputs: a code task whose `Predicted` or `Outputs` path is git-ignored or under the work folder fails `cs-plan check`. Such a file is never committed, so the merge loses it. `Type: report` tasks keep the work-folder rule, because their file is outside any repo by design. Mechanism: `check_output_paths` in `pipeline/plan_outputs.py` (prefix `outputs:`).
- D3 lead-step inputs up front: a missing `Inputs:` path must match an `ops-N` manual row that the task depends on (plan check, `pipeline/plan_report.py`). The driver blocks once, before any dispatch, on every open `ops-N` step that no task depends on (`pipeline/ops_preflight.py`, called from `pipeline/cli_wave.py`). Reason: the lead knows its steps before the run starts, so the driver asks for them before agents are dispatched, not in the middle of a wave.
- Docs cite check at every stage end: script step `docs-cite-final` runs `steps_finaltest.py --doc-cites` on every `*.md` under `docs_dir`, changed or not; a `path:line` cite that does not hold fails the stage (fenced blocks and generated docs are skipped). Switch `docs_cite_final` in pipeline.json. The step runs after the docs step; when the docs writer rides beside the audits, it runs right after the first audit batch (the docs writer's batch), so it sees the writer's output. Reason: a stale cite in a doc the stage did not touch was never checked.
- Docs freshness audit (item 11e): one `freshness-auditor` pass (Haiku, low, read-only, never escalates) per feature, in its finish phase, in the first audit batch beside sec and arch. It compares the feature's changed code (`git diff base...work`) with the docs folder and the tests, and reports stale or missing doc statements and changed behaviour with no test. FIXES goes through the normal fix round. Switch `docs_fresh_audit` in pipeline.json. Mechanism: `_first_audits` and `_freshness_clause` in `pipeline/audit_phases.py`. Reason: a feature could finish with its docs describing the old behaviour, and no audit compared them with the code.
- docs-impact is a plan warning (task-22): the `docs-impact:` kind is `WARN` in `pipeline/plan_problem.py` `KIND_LEVELS`, so `cs-plan check` stays OK and the plan stays valid when a doc cites a path the task changes without editing it. The job-time check (`docs_impact.check` on the real diff) is unchanged. The final-docs brief (`_docs_step` in `pipeline/phases.py`) and the docs-writer agent run `cs-plan check --stage <stage>` and fix every `docs-impact:` line it prints, so the stage ends with those docs fixed. Reason: a plan-time warning blocked a valid plan on a doc the stage would fix anyway.

## Driver limits (phase 04-driver-limits, 2026-11-26)

Reason: a usage-limit wait must not hang the driver on one long sleep, and its tests must not sleep for real.

- D4 limit waits: `claude.limit_wait` parses every reset form the notices use (`resets in N minutes`, `resets 20:00 (UTC)`, `resets Nov 27, 8pm (UTC)`); a form it cannot read is an unknown wait of `LIMIT_FALLBACK_S`. `claude.session` sleeps the wait in `limit_recheck_s` slices (setting `LIMIT_RECHECK_S`), re-reads the clock after each slice, and takes the clock and the sleep as keyword arguments (`now`, `sleep`) so the tests drive it with fakes. Reason: one long sleep could not be interrupted or re-checked, and a real sleep made the tests slow and flaky.
- D5 timed-out skip (2026-11-26): an acceptance step that hit its time limit is `timed out, not verified` (`slow_suite.REASON`, `slow_suite.record` keeps the row for the retro; the timeout limit is `ACCEPTANCE_CMD_TIMEOUT_S`, the timing flag is `acceptance_timing_flag`, `script_timeout_s` does not change it). The skip event of such a step carries the flag `timed_out`. `cli_orch` `cmd_reset` (skip) refuses such a step without `--note`, before any write, and records `timed_out` on the skip event with the note. `pr_ops.skipped_notes` puts one line per such skip and its note into the PR body beside the browser-check note, so the owner sees who verified it.
- D6 install check: after each phase merge, while another phase is open, the driver runs `pipeline_install_check` (`install_check` in `cli_feature.py`); a nonzero exit blocks before the next phase, and the phase stays done. This repo sets `scripts/sync-claude-config.sh --compare {work_branch}`, which writes nothing and exits 10 when `~/.claude` differs from the work branch.
- D7 CI unavailable (2026-11-26): project setting `ci_available` false means the repo has no CI runs. `pr_ops._ready` then marks the PR ready without the CI wait, and `pr_ops._merge` skips the check wait; both keep the local gates (`_gates_gate` blocks red before the push) and the squash-forbidden check, and the PR body names the rule. The master-merged step does not run the gates again: it relies on the pr-ready result. Default (absent or true) is unchanged.

## Cite verify (retro-m25, cite-verify)

Source: `<workspace>/<project>/.work/m25-ui-impl/orch.jsonl` (1598 lines; some lines are plain strings, so jq prints benign `Cannot index string` errors for them). Filter used (report events of the three tasks whose `why` mentions cite, or whose verdict is BLOCKED):

```
jq -c 'select(type=="object" and .ev=="report" and (.task=="task-25" or .task=="task-36" or .task=="docs-cite-final") and ((.why//"")|test("cite";"i") or .verdict=="BLOCKED")) | {id,task,role,verdict}' <workspace>/<project>/.work/m25-ui-impl/orch.jsonl
```

- docs-cite-final: 1 cite-related event (a532 script FAIL: cite to the missing file `docs/modules/extension.md` (its line 23 was cited) does not hold; retry a533 DONE). 0 BLOCKED. Verdict: cite failure, not zero; the 0-BLOCKED row holds.
- task-25: 5 cite-related events (a458, a460, a463 script FAIL `cite check: a path:line cite does not hold`; a459, a462 dev DONE rework of those cites). 0 BLOCKED. Verdict: cite failure, not zero; the 0-BLOCKED row holds.
- task-36: 2 cite-related events (a659, a662 script FAIL `cite check: a path:line cite does not hold`). 0 BLOCKED. Verdict: cite failure, not zero; the 0-BLOCKED row holds.

Verdict on retro report b (section B, row cite check, 0 BLOCKED rows): the 0-BLOCKED count holds. The claim of zero cite causes does not hold: 6 cite FAIL events were caught and retried (5 script `cite check` FAIL plus the docs-cite-final FAIL, all listed above). Cite checks fail, they do not block, so the row count is right and the cause count is wrong.

## Denial messages and routing log (retro-m25, phase 04-denials-routing)

Reason: a denied command must tell the agent the allowed form at once, and an Opus or off-rule Sonnet dispatch must be visible in the log without reading every event.

- Denial message rule (`b642418`): the first line of every guard deny reason names the allowed form (`model_guard.py`, `review_guard.py`, `write_guard.py`); write_guard also names the worktree path. No new deny rules were added; the five denial forms stay as they are.
- Retro denials fix line (`8ce37ad`): `retro/denials.py` prints a fix line for the multi-operation and classifier families, so the retro report names the change to make, not only the count.
- Route why (`775db1c`): every Opus dispatch logs its why as `route: <reason>` (auditor rerun, effort-high audit, lead request). A Sonnet dispatch logs its E1 letter (`E1(a)` to `E1(d)`).
- Routing log checks (`pipeline/routing_log.py`, fb6b78c): `unlogged_routes` lists a Sonnet or Opus dispatch with neither an E1 letter nor a `route:` prefix; `off_rule` lists an E1(a) dev dispatch before its Haiku tries and an E1(b) dev dispatch before its dev ESCALATE reports (E4). Both read the task's own events in `orch.jsonl`.
- Docs: `practices/orch-pipeline.md` "Rounds and fix routes" names `routing_log.py` and the `route:` why; `ORCHESTRATOR.md` "Models: Haiku first" has one line on what the off-rule check flags.
- Phase 05 note: `docs/modules/pipeline.md` (created by phase 05) lists `routing_log.py`. This phase does not touch it.

## Retro m25 followup (retro-m25-followup)

Reason: the fixes of the followup stage, each named by its behaviour and code file (see `docs/modules/scripts.md`, "Followup behaviour").

- Override order: the project settings are the defaults (`agent-pipeline/tools/pipeline/configuration/defaults.py`), then `pipeline.json`, then `pipeline.local.json` in the workspace, then the `PIPELINE_OVERRIDES` env JSON last. A later layer wins. Mechanism: `project()` in `agent-pipeline/tools/pipeline/configuration/project.py`. Reason: a machine-local value must override the shared file without a commit, and a one-off run must override both.
- Gate cap: the host-wide gate limit is the `gate_slots` setting (`agent-pipeline/tools/pipeline/gate_slots.py`), not a wave-width option. Reason: the cap must hold across every driver on the host, and a wave width is per stage, so it cannot bound the gate runs of two stages at once.
- Heavy gate slot: a heavy gate (brief line `Heavy: yes`, or the `gate_heavy` setting) holds one heavy slot plus a normal slot, heavy first. Reason: a browser gate must not run twice at once and must not outlive its gate.
- Audit result: the efficiency audit result is kept in `agent-pipeline/tools/retro/efficiency-audit.txt`. Reason: the audit numbers are a recorded result, so a later retro reads the same file instead of a re-run.
- Verify (owner or lead step, not run by this stage): run one gate-on cleanup stage in a consumer repo, and one stage that uses the new plan checks, both without a hand-made block. Pass means neither stage needs a manual block to reach its gates. Until this step passes, the followup is verified only by its tests.

## Stage retro-m25-followup2: docs of the changed behaviours

Reason: the changed behaviours of the followup stages had no doc names; `docs/modules/scripts.md` ("Followup behaviour") and `docs/ARCHITECTURE.md` name each one with its code file now.

- Needs lines: a task file's `Needs: <repo path> :: <literal>` line makes the plan fail when the path is missing or lacks the literal, unless a task the task depends on lists that path in its Predicted paths (it creates the file first). Reason: a task must not start before the fact it needs exists in the repo.
- roadmap_file marker: a pipeline.json `roadmap_file` names the roadmap; an auditor FIXES list whose severe lines all repeat open roadmap items counts as CLEAN. Reason: a known roadmap item must not block a stage again and again.
- Finding of `docs/cost-lp-nav.md`: wave 0 cost has a code cause, the job worktree setup (`worktree_setup` and `worktree_requirements` run in each new job worktree). Fix: set the two keys in pipeline.json to reuse one venv. The wave share and the lp nav share are not derivable from the tree. Reason: the setup cost is the cause that the code shows.

## Cite check: ambiguous bare names (driver-gates, task-9)

- A cite whose file is a bare name (no directory) that matches two or more worktree files fails with `is ambiguous:` and lists every candidate path, sorted. A bare name with no match still fails with `is missing`. Reason: the author sees which file the cite meant without a grep.

## PR gates: check runs, findings and fix round (pr-findings, task-12)

Reason: the pr-ready and merge steps decided from the local run alone; a red CI check or a new code-scanning alert could pass the merge. The modules are described in `docs/modules/pr-gates.md`.

- D8 settings (`agent-pipeline/tools/pipeline/configuration/defaults.py`):
  - `checks_optional`, default `[]`: names of CI check runs whose red result does not block pr-ready (for example `["codecov/patch"]`). Empty means every check run blocks. Reason: a non-gating service check must not block a merge, but a required check always does.
  - `findings_fix_rounds`, default `2`: most fix rounds one pr-ready FAIL on new PR alerts may start (`_ready_rounds` in `pipeline/phases.py`). The round after the last one runs `--final` and is BLOCKED. Reason: a bounded round fixes the findings without an open loop.
- D9 Dependabot and secret-scanning alerts have no per-branch view, so `pipeline/pr_findings.py` counts an alert as new when GitHub created it after the PR. Code-scanning alerts are compared with the base branch by rule, path and message. Reason: a repo-level alert created before the PR is not caused by it.
- Fail closed: a check-run or alert read that fails blocks (`CiReadError`, `FindingsReadError`); it is never read as "no checks" or "no alerts".
- Merge re-check: the merge names the checked head sha with `--match-head-commit`, and there is no force path. Reason: a head that moves after the check must be checked again, not merged.

## Tool modules under 500 lines (later-batch-12)

Reason: the architecture audit flagged `steps.py` (should-fix S1) and `retro_numbers.py` (should-fix S2) as oversized and skipped them in earlier batches. Both are split now, and the audit S1 and S2 are closed. Each split moved code unchanged; the old module re-exports its names. The new modules are listed in `docs/ARCHITECTURE.md` under "Split tool modules".

## Five pipeline fixes: plan checks, retry hint, ui e2e audit (later-batch-13, task-7)

Reason: five fixes changed plan checks and the retry text, and the docs did not name them. Each is in `docs/ARCHITECTURE.md` under "Pipeline".

- Predicted limit 8: a task with more than 8 predicted files fails `cs-plan check`, down from 25. Reason: a smaller task is reviewed and retried on a smaller diff.
- Test comment check: a `Test:` line ending with a trailing ` #` comment fails the plan (`test-comment:`). Reason: the gate reads the comment as an argument and the dev ends BLOCKED.
- Gate path_flags: a `gate_usage` entry may list `path_flags`; a path passed to that gate must follow one of them. Reason: a path that no flag introduces reaches the gate as a bad argument.
- ui e2e plan check ignores audit-fix tasks: a fix task never counts as the e2e task (`skip_fix` in `has_e2e_task`). Reason: the e2e task is the one the plan names, not a fix made later.
- e2e audit fix cause: the audit skips the e2e re-check after the `cleanup` step ran, because cleanup deletes the task files the check reads. Reason: the check cannot run on deleted files, and it was already decided before cleanup.
- BLOCKED retry hint: an agent step's suggested `orch.py retry --step` carries a `--note` text; a merge or script step does not. Reason: a note only helps an agent step.

## Per-file test pass (test-pass, phase 02-per-file-pass)

Verdicts over the 17 fragments docs/inventory/test-pass/batch-NN.md (658 test files, the frozen manifest): keep 629, change 29, merge 0, delete 0.

Count command: grep -h -o '| \(keep\|change\|merge\|delete\) |' docs/inventory/test-pass/batch-*.md | sort | uniq -c

Changed files (path - verdict - reason):
- agent-pipeline/tools/tests/test_configuration_facade.py - change - facade key names and defaults; test_default_flags_hold_bash_entries was weak (mutation dropping BASH_ALLOW from the flag string passed it), now test_default_flags_hold_every_bash_allow_entry; the mutation fails it
- agent-pipeline/tools/tests/test_context_eval.py - change - recall, overlap and spread; test_spread renamed to test_spread_is_min_and_max_and_zero_for_empty (name was vague); mutation of spread (min to max) made it fail
- agent-pipeline/tools/tests/test_gates_final.py - change - removed hasattr assert that pinned nothing about the preflight and the unused branches import; preflight test now asserts the commands it asks for
- agent-pipeline/tools/tests/test_graph_merge_units.py - change - file read in full (674 lines): five duplicate graph_merge_fix job_info patches in setUp and test bodies removed; test_script_done_skips_the_fix_and_refreshes_index_once renamed to dispatches_the_next_wave (index refresh was not asserted); prompt pins are the dispatch contract
- agent-pipeline/tools/tests/test_json_prompts.py - change - two test names did not state the claim; renamed to *_ends_with_json_answer_tail
- agent-pipeline/tools/tests/test_parse_remote.py - change - rename test_table to name the claim; add mixed-case scp case so host lowercasing is pinned
- agent-pipeline/tools/tests/test_plan_check_names.py - change - name claims complete list; asserts check unique and count 192 only: rename to match asserts
- agent-pipeline/tools/tests/test_plan_files_qrun.py - change - renamed test whose name claimed two functions but asserted one (name not true)
- agent-pipeline/tools/tests/test_plan_model_flag.py - change - open() without close replaced with a with-block so the file handle is closed (tempdir cleanup was already addCleanup)
- agent-pipeline/tools/tests/test_plan_publish_line.py - change - split PublishLine base so RequestCopyAndAppend no longer re-runs 6 inherited tests
- agent-pipeline/tools/tests/test_plan_rules.py - change - 34 tests pin size caps, gate mentions, untracked/nested-repo git checks, done_when, acceptance globs, release flag, generated delete, skip-gate; moved misplaced __main__ block to file end so it runs every class
- agent-pipeline/tools/tests/test_plan_testcmd.py - change - 19 tests assert bare-pytest, testban, qrun-op and test-comment errors and levels; renamed test_python_dash_m_pytest_warns to _is_one_problem (it is an error-level problem, name was false)
- agent-pipeline/tools/tests/test_pr_poll_log.py - change - field-scan sweep check looked up a nonexistent function, so it passed with the field anywhere; now asserts the field is inside _sweep; stale OPEN_PR fixture gets number and baseRefName
- agent-pipeline/tools/tests/test_retry_note_help.py - change - source-pin test matched the module docstring, not the help text; now checks the help= line that carries the phrase
- agent-pipeline/tools/tests/test_split_agent_files.py - change - removed test_both_files_under_500_lines: duplicate of test_split_modules line limit; removed _lines helper and HERE/LOCALMODEL constants it used
- agent-pipeline/tools/tests/test_split_ask_code.py - change - removed test_both_modules_under_500_lines: duplicate of test_split_modules line limit; removed its _lines use; test_no_new_module_over_500_lines kept (checks every search/ module)
- agent-pipeline/tools/tests/test_split_audit_phases.py - change - removed ModuleSizeTest: duplicate of test_split_modules line limit; removed PKG and MAX_LINES
- agent-pipeline/tools/tests/test_split_briefs.py - change - removed LineCap: duplicate of test_split_modules line limit; removed PIPELINE and SPLIT_MODULES
- agent-pipeline/tools/tests/test_split_claude.py - change - removed ClaudeSplitSize: duplicate of test_split_modules line limit; removed LINE_LIMIT
- agent-pipeline/tools/tests/test_split_cli_orch.py - change - removed CliOrchSplitSize: duplicate of test_split_modules line limit; removed LINE_LIMIT
- agent-pipeline/tools/tests/test_split_cli_plan.py - change - removed test_both_modules_stay_under_500_lines: duplicate of test_split_modules line limit; removed PKG
- agent-pipeline/tools/tests/test_split_cli_wave.py - change - removed SizeTest: duplicate of test_split_modules line limit; removed TOUCHED and _line_count
- agent-pipeline/tools/tests/test_split_localdev.py - change - removed test_split_modules_under_limit: duplicate of test_split_modules line limit; removed LINE_LIMIT; test_localdev_loses_at_least_the_moved_lines kept
- agent-pipeline/tools/tests/test_stage_recall_packs.py - change - test_none named nothing; renamed to test_no_context_files_gives_empty_list, rest keep (tracked_mkdtemp)
- agent-pipeline/tools/tests/test_stage_resolve.py - change - setUp left pipeline.json handle open; now with-block write; resolver pins keep
- agent-pipeline/tools/tests/test_starter_tools.py - change - file handles left open by repo_with, draft and load; now with-blocks; detect and parser pins keep
- agent-pipeline/tools/tests/test_strata_env.py - change - phase files written with open().write leaking handles; now with-blocks; probe and preflight pins keep
- agent-pipeline/tools/tests/test_ux_run.py - change - no-block test now also asserts the VERDICT: FAIL output, not only exit code; mutation: verdict prefix removed, test red
- agent-pipeline/tools/tests/test_worktree_subject.py - change - test_predicted_suffix_needs_a_directory_part had an OR assert: the suffix clause M9 survived; split into three asserts, one matching only through the suffix rule; M9 now killed, reverted

NEED rows: none. No fragment row carries a NEED: entry, so no open cross-batch work is listed.

## Test suite speed and stability (test-pass, phase 03-speed-ci-score)

Before/after, from the cleared files stability-after-phase-3 (section 5) and test-baseline-after-phase-2 (see Internal file groups (public-image)). The before column had 4 cwd-caused red files; the after column has 0 failed in every run.

| Measure | Before (after phase 2) | After phase 3 |
|---|---|---|
| Tests collected | 5906 in 656 files | 5917 in 656 files |
| Test wall, `scripts/dev.sh test` (ptest) | 69.4 s | 65.1 / 68.7 / 70.2 s (3 runs); shuffled 69.7 / 69.1 s |
| Cov wall, `scripts/dev.sh cov` (ptest) | 110.6 s | 121.43 s, exit 0 |
| Slowest-list sum (`--durations=60`, serial) | 109.97 s over 60 entries | 52.35 s over 60 entries |
| Skipped tests (pytest `-rs`; ptest shows 10, the 3 integration tests are not in it) | 13 | 13 (all opt-in by env var; zero is a later-batch task) |

Cov wall rose from 110.6 s to 121.43 s: it is under the 150 s phase limit, but it is not faster. Only the test wall and the slowest-list sum dropped.

xdist verdict (from the cleared file xdist-trial): xdist is not adopted for `cov`. `covx` stays an opt-in command. Of the three conditions (covx under 150 s, green, coverage not lower than cov) only the first holds (135 s < 150 s). The xdist runs are not green (21 failed vs 4 under ptest cov), and covx coverage 94.64% is lower than cov 95%.

Score after phase 3 (from the cleared file test-score): Speed B, Isolation and cleanup B, Determinism A, Assertion strength B, Duplication B, Naming B, Guard coverage of risky seams C.

Guard coverage C was a fix task of the score: `conftest.py` `pytest_sessionfinish` now fails a pytest session that ends with a live child process (helper `tests/support/child_leak.py`, test `test_child_leak.py`; xdist: each worker checks itself). The full pytest suite, serial and `-n auto`, stays green with it. A fresh read-only agent regraded the dimension B-: the guard worked only under pytest. The CI path `scripts/dev.sh test` (`ptest.py`) now has its own guard: each file runs in its own session, `pipeline/session_procs.py` lists survivors after it ends, kills them and fails the file (`test_session_procs.py`). The full ptest run stays green (658 files, 0 failed). The dimension was not graded again after this second fix.

Sync: after the master merge, `~/.claude` is synced from master with `scripts/sync-claude-config.sh` (phase 04).

## Soft scope for Predicted paths (review-scope, task-11)

Predicted paths are a soft scope: the planner's expected file set, not a limit. No check bans a path: the retry note check, the plan check and the scope guard refuse nothing by path. A dev that needs a file outside the list edits it and the change stays. The `scope-list` step (`scope_list.py`) runs once per dev DONE before the reviewer and writes the files the job changed outside Predicted paths, with their diff stat, into the stage's reports folder; it never fails a task. The reviewer judges each listed file and fails only a shortcut, never a location. A reviewer report line `SPEC-CONFLICT:` says that the Done line contradicts the plan or the code path the plan needs: it raises an ask to the lead, not a failed round, and the lead amends the task file. The affected-set check of `cs-plan check` compares each task's `Affected tests:` line with the `affected.py` output for its Predicted paths and warns with the missing test files. A retry note keeps the form `edit <path>:<line> <what to change>`; a long note goes into a file under the stage notes folder, given to `retry --note-file`, and the dev gets the file path.

## Clean-code tools (clean-code-tools stage, owner decision)

The project's own linters do the measuring; the pipeline only asks. The auditor and reviewer agents read the linter config and the gate output, and report whether each rule is enabled or missing. No rule is forced on a project: a project that leaves a rule off names it, and the report shows it as off.

Ruff rules left off, with the reason:

- ARG (unused arguments): noise on callbacks and handlers whose signature a framework fixes.
- FBT (boolean positional arguments): noise; a keyword-only flag reads well and the code keeps it.
- T20 (print calls): the CLI tools print their output on purpose.
- TRY (exception style): noise; the code keeps its explicit handling, and the review checks it.
- PTH (pathlib over os.path): churn without a bug fixed; not worth a sweep.
- D (docstrings): noise; names carry the meaning, and the docs step writes the prose.
- ANN (annotations): covered by mypy and the dev check (strict typing, disallow_untyped_defs).
- E501 (line length): the formatter wraps lines; the rule repeats its work.
- PLC (import cycles and similar pylint checks): covered by mypy and the dev check.

Gates: `ruff_baseline` fails on a ruff hit that is not in its baseline folder `.ruff-baseline/`. `no_pipeline_literals` fails on a literal (branch name, path, timeout) in pipeline code that is not in `.ruff-baseline/no_pipeline_literals.txt`. Each baseline only shrinks: a fixed hit leaves the file, and no hit is added.

PR title type: the architect chooses `fix` by default. A stage PR title with type `feat` cuts a minor release, so `feat` needs the brief to name `release: minor` or `release: major`. `cs-plan check` warns on a `feat` title without that line.

## Internal file groups (public-image)

Decisions held by the internal files before they were cleared. Readers per file: docs/research/internal-readers.md (task-1). Each line keeps the verdict the file gave; the file itself is gone from the tree.

- part-agents: loader table for the `agent-pipeline/agents/*.md` files (bytes, loader, trigger per file); the agent files are the source, read at dispatch.
- part-findings: review of the agent and practice files: 7 duplicate clusters (3 identical blocks: caveman block, E1-E4 ladder, plan-check rules), dead refs none verified missing, 5 doc-vs-doc contradictions (e.g. BLOCKED rules in the dev agent; master-only rule in pipeline-dev); no code check.
- part-practices: loader table for 32 practice files, 0 bodies read; files over 15000 bytes: orch-pipeline.md, planning.md, pipeline-dev.md; no runtime loader found for docs.md, localdev.md, orch-pipeline.md, plan-review.md, providers.md.
- part-prepare: prepare-repo gap candidates a-m: present 3, partial 4 (b, c, f, h), not needed 3, missing 3 (g, k, m); 2 extra missing; no prepare-related incident note.
- part-rest: loader table for 16 skill, command and CLAUDE/ORCHESTRATOR files; none partial.
- stability-after-phase-3: rerun after phase 3: 0 red in every suite run; cov 121.43 s, exit 0; cs-qrun exits 3 whenever a run has skipped tests, even when pytest exits 0.
- test-baseline: first measurement, before the isolation changes: 5941 tests collected in 660 files; superseded by the after-phase-2 measurement.
- test-baseline-after-phase-2: re-measure after phases 1-2: 5906 tests in 656 files, 4 cwd-caused red files; the "before" column of the test-pass speed section.
- test-score: grades after phase 3: Speed B, Isolation and cleanup B, Determinism A, Assertion strength B, Duplication B, Naming B, Guard coverage of risky seams C; the grades are in the test-pass speed section.
- xdist-trial: xdist not adopted for `cov`; `covx` stays opt-in (135 s, 21 failed vs 4 under ptest cov, coverage 94.64% vs 95%).
- trials/mistral-trial: Large 4 kept for dev tier 2, final-docs, plan review and fix-plan, and as usage-limit fallback; not used where Haiku works (about seven times Haiku cost on an easy task).
- trials/mistral-trial: setup fixes kept as recorded: Bash permission `always`; include_project_context false; hook deny for calls outside the job; read-only `--add-dir` for the practices folder; stop rule in the brief; `lp` named in the brief.
- trials/bakeoff-result: Large 4 only (owner decision 2026-12-01); run 1 gate pass, 45 steps at the cap, about $0.163; run 2 gate pass (102 tests), 33 steps, about $0.104; no run recorded for the other candidates.
- trials/usage-audit: architect (Sonnet, $5.703) and the arch and sec auditor first pass stay on Claude; E1 ladder dev, E1 reviewer, merger fix and Opus reruns are fallback only; plan-reviewer, final-docs and fix-plan default to Haiku.
- research/auto-fixer-hooks: the fixer hooks into the run path at `session` and `run_claude`; the fixer event and the retro Fixer runs section are planned, not wired; `scripts/pipeline_auto.py` has no exit-4 branch.
- research/mistral-refusals: the refused recursive grep calls are the intended `_recursive_reason` rule (rule kept); the `cs-plan check --stage` failure comes from `resolve_stage` under the default `--dir`: fix the caller, do not widen `vibe_confine` or the worktree reach.
- research/retry-hardening-cut-cause: no confirmed pipeline defect; the driver gets an external stop signal, sender unknown; `kill_on_signal` should log the signal number, sender pid and time before it kills the groups.
- research/retry-hardening-vibe-refusals: refused dev calls were a `cd` out of the job worktree (`_cd_reason`) and a `cd` before a pipe with a recursive grep (`_recursive_reason`); dev needs in-worktree search with relative operands; keep the full refused-call text per dispatch.

Result lines:

- inventory/test-pass: kept - test_per_file_pass.py `check_fragment` reads `batches.md` and every fragment.
- inventory/planner-rules-inventory: kept - validate_inventory.py `validate_path` reads it (fixed path).
- inventory/part-agents: cleared - reader none.
- inventory/part-findings: cleared - reader none.
- inventory/part-practices: cleared - reader none.
- inventory/part-prepare: cleared - reader none.
- inventory/part-rest: cleared - reader none.
- inventory/stability-after-phase-3: cleared - reader none in code; doc link only, now text in the test-pass section.
- inventory/test-baseline: cleared - reader none in code; doc link only, the link in docs/modules/tests.md is removed.
- inventory/test-baseline-after-phase-2: cleared - reader none in code; doc link only, now text in the test-pass section.
- inventory/test-score: cleared - reader none in code; doc link only, now text in the test-pass section.
- inventory/xdist-trial: cleared - reader none in code; doc link only, now text in the test-pass section.
- trials: kept mistral-research (vibe_bakeoff `DEFAULT_DOC` reads it) and mistral-routing (test_providers_router `TRIAL_DOC` reads it); cleared mistral-trial, bakeoff-result and usage-audit - reader none in code. `agent-pipeline/practices/providers.md` still names mistral-trial as the report place (final-docs step).
- research: kept internal-readers (linked from this section); cleared auto-fixer-hooks, mistral-refusals, retry-hardening-cut-cause and retry-hardening-vibe-refusals - reader none in code (the vibe-refusals file is cited in a test docstring only); the four files stay untracked under `.notes/research/`.
- AUDIT.md: kept - read by the pipeline audit tools and the briefs; no private text found, nothing stripped.

## sys.path inserts and the JS gate (front-door, task-12)

The tools run as scripts by path through the cs-* launchers, with no install step, so no packaging is done. The `sys.path` inserts stay, and so does the blanket E402 ignore: a module-level import after an insert is the normal shape of these scripts.

JS gate: lizard runs through `scripts/dev.sh ccn`, and `node --test` runs in CI. No npm dependency is added. Shell and Dockerfile lint thresholds: shellcheck warning, hadolint error.

## Later-clear-2 backlog: closing record (task-20)

Each line gives one item of the later-clear-2 backlog (items 1 to 26), its status and the evidence: the stage task that fixed it, or the earlier commit or research note that settles it.

- Item 1 (install check fails, stage blocks): fixed in task-1; new setting `pipeline_install_sync` runs the sync and checks again.
- Item 2 (planner names no record writer; version bump): the version bump changes the tree, so the gate runs again; not a defect (see the gate-flow research note, section C2). The planner rule for the record writer is in task-16.
- Item 3 (test pins and asset names, changelog name, git flags): fixed in task-16 (planner names the exact asset next to a sha256 pin) and task-18 (PR body part); the release steps are fixed in task-13.
- Item 4 (a second fixer session starts for an unchanged needs-lead block): fixed in task-2.
- Item 5 (role dropped from the orch next dispatch; cut vibe run read as a stop): fixed in task-3 (points 1 and 2); point 3 is a planner rule in task-16.
- Item 6 (record task cites its own job commits; no fix task for an unfixed item): fixed in task-16 (the record rule and the fix-task rule for planner and dev).
- Item 7 (acceptance reviewer fails a repo with no claude-safe files): the foreign-repo gate is already done by commit f8d75ba9; the reviewer retry note is fixed in task-6.
- Item 8 (tests depend on the host: real `claude` and `gh`, claude-safe files above the test): already fixed by f8d75ba9; the suite-wide trap is task-10, the entrypoint HOME part is task-11, the bare copy outside the checkout is task-15.
- Item 9 (audit and planner read a shortened check log): fixed in task-16 (auditors and planner read the full tool output).
- Item 10 (hadolint warnings and shellcheck in the repo check): fixed in task-11.
- Item 11 (driver stop with no cause; dispatch not re-run): fixed in task-12 (the stop names its signal and the cut dispatch re-runs without a lead ask).
- Item 12 (new test files outside the Test line; gate stays green on a surviving mutant): fixed in task-4 (the gate runs the changed or new test files of the job diff).
- Item 13 (affected list names a test ptest cannot run): fixed in task-5 (only runner-discovered files are listed); the last sentence of this item, the missing fixer session for the block, is fixed in task-2.
- Item 14 (report-type task with a relative work-folder path in its Test line): fixed in task-5.
- Item 15 (acceptance items with no producing task; owner-judgement items fail the step): fixed in task-6.
- Item 16 (changelog file name only half configurable): fixed in task-13 (setting half: the release steps read `changelog_file`) and task-16 (fixer half).
- Item 17 (`retry --verify` report names no mutation): fixed in task-19.
- Item 18 (UI end-to-end audit reads only the current phase): fixed in task-9.
- Item 19 (fix tasks added mid-run do not get a plan check): fixed in task-17.
- Item 20 (cancelled CI jobs of a superseded run count as red): fixed in task-8 (only runs of the current head sha count; a superseded cancelled run is pending).
- Item 21 (`retry --verify` cannot clear a used-up reviewer cap): fixed in task-19 (the ask names `retry --from review`, and verify refuses a used-up cap).
- Item 22 (re-audit runs after the merge with no base and head sha): fixed in task-9 (briefs name base sha, head sha and changed files).
- Item 23 (audit sessions hit their turn cap): fixed in task-9 (auditors get the changed-file list and a smaller scope).
- Item 24 (planner cannot write the acceptance checklist): fixed in task-7 (`cs-plan acceptance` sets it from a file).
- Item 25 (audit nits: name formats, duplicate notes, retry value, gate skip key, home path scrub, CI log marking, lint tool cache): fixed in task-14 (N1 to N3), task-18 (S15, S17, S18) and task-11 (S19).
- Item 26 (retro: stop count and fixer cost): no further work. The stop count and the fixer cost come from the causes of items 1, 4, 11 and 13, which are fixed; the high-cost wave is one wave against the median wave, not a defect.

Later.md items after item 26 are outside the 26 items of this record.

## Later-clear-3 backlog: closing record (task-6)

Each line gives one item of the later-clear-3 backlog (items 1 to 9), its status and the evidence: the stage task that fixed it, or the earlier commit or retro numbers that settle it.

- Item 1 (planner names no guard for a subprocess test): fixed in task-1 (first rule: a task adding subprocess or path tests names `test_subprocess_env_home` and the home-path gate in its Done).
- Item 2 (Done test list does not match the kind of the rule it cites): fixed in task-1 (second rule: the list is checked against the rule kinds).
- Item 3 (derived test list in a bare copy has no stated exclusion): fixed in task-1 (third rule: a stated exclusion rule or a named exclusion constant).
- Item 4 (review findings on the stage): fixed in the stage by commit 18f66cf3.
- Item 5 (changelog lines hold a home path): fixed in task-2 (the changelog section drops or rewrites such a subject, using `PUBLIC_HOME_PREFIX` and `PUBLIC_ROOT_HOME_PREFIX`). Item 5b (a new suite-wide trap runs without the old tests): fixed in task-1 (fourth rule).
- Item 6 (driver keeps old tools after a merge that changed them): fixed in task-3 (`driver_reexec` re-executes the driver after a landed wave merge that changed tools; one re-exec per merge, guarded by an env marker).
- Item 7 (plan test selector and vibe read dirs): fixed earlier. The plan_ptest glob expansion is commit c3508950 with its selector test; the vibe read dirs are commit 97761c85.
- Item 7b (driver blocked, and a stage with an open ask, gives no notice): fixed in task-4 (`cs-plan task` names the open ask on stderr).
- Item 8a (plan problem stops the run and the review did not run, with no notice): fixed in task-4 (`cs-plan run` says the review did not run).
- Item 8b (fixer labels a failure flaky before finding its cause): fixed in task-5 (fixer rule: flaky only after a rerun in the same tree layout; a CI skip is cause code or environment; a retry note carries a path).
- Item 9 (retro: stop count and retry cost): no code change; recorded with the later-clear-2 retro numbers: 7 `ask_main` stops, 9 retries and skips, and one useless escalation (task-15). The causes are the later-clear-2 items already fixed (see the later-clear-2 closing record).

Later.md items after item 9 are outside the 9 items of this record.

## Plan-stage efficiency (plan-hardening, task-15)

Each line gives one plan item of the plan-hardening stage (task-1 to task-17), the planner waste it cuts and the evidence from the plan-stage efficiency report (its section 3, waste patterns 1 to 5, and its section 1 per-stage numbers). Items with no row in that report say so.

- task-1 (one task-limit rule, `limit_rule_text`): evidence waste 2. A 20-task plan was written twice, then a third plan wrote no tasks: $3.92 of $4.98 discarded (79%), about 1020 of 1349 s. The rule now states `phase_size` for a stage and `max_tasks` for a phase.
- task-2 (Test line may name the test file the task creates): evidence waste 1. Most common cause of plan-fix: 10 Test lines in one stage and 7 in another were rejected at plan check and rewritten by hand.
- task-3 (Test-line autofix for a runner missing at HEAD): evidence waste 1. A `.venv/bin/python` Test line failed at HEAD with exit 127; 59 check errors in one first check.
- task-4 (Done-path lint resolves a unique basename): evidence waste 3. First check of one stage gave 36 done-path errors; a phase gave 4, then a BLOCKED plan-fix and a needs-lead fixer run.
- task-5 (report task may name its report folder): evidence waste 3. A phase named a git-ignored report folder on its Done line and failed the ignored-done lint.
- task-6 (gap class keys, previous-gap checklist, repeat detection): evidence waste 4. One stage had three plan-review FAILs in a row on the same gap class.
- task-7 (documented `- none:` acceptance form): evidence waste 5. A stage BLOCKED with an empty `## Acceptance checklist` that no command could write; another had its checklist hand-edited in Plan.md.
- task-8 (write_guard sanctioned write path for a report task's Outputs): no row in the efficiency report; the item comes from the plan rules for report tasks.
- task-9 (changed-test check picks the runner by file type): no row in the efficiency report; the item comes from the changed-test runner's handling of runner lines.
- task-10 (plan-init backup of root plan files; one-prefix phase folders): no row in the efficiency report; the item comes from the replan path.
- task-11 (phase conversion keeps every task): evidence waste 2. The 20-task plan of task-1 needs a split into phases, not a replan.
- task-12 (planner brief rules module: limits, Test-line forms, path rule, empty form): evidence waste 1, 2, 3 and 5. The four rules are one brief block the planner reads.
- task-13 (wire brief rules, Test-line autofix and phase conversion into plan run): wiring of task-3, task-11 and task-12; no row of its own.
- task-14 (wire gap history, previous-gap checklist and repeated-gap check): evidence waste 4 and the flag threshold "same gap key in 2 consecutive reviews" from section 4.
- task-15 (this docs record): docs of tasks 1 to 16; no code.
- task-16 (acceptance step runs a none-only checklist as a pass): evidence waste 5. A none-only checklist was executed as a command and failed the acceptance step.
- task-17 (later-notes clear: script removes cleared bullets): not landed when this record was written. Evidence is the later-notes file, not the efficiency report; it lands in task-17.

Later items of the efficiency report (section 4 flag thresholds, Opus escalation on large stages, plan-context recall) are not plan items of this stage: they are open and no task covers them.

## Later-clear-7: parallel hint, Done rule, Vibe reads and path rule (task-6)

- The parallel hints were false positives from an all-pairs rule, not planner habit. The old rule listed every pair of tasks in different waves with disjoint paths, even when the later task could not move into the earlier wave. The planner had placed those tasks for a reason, so the hints misled. `_actionable_pairs` (plan_parallel.py) now lists a pair only when the move is possible, and the hint stays a warning.
- Stage wall time is measured, not deferred: task-7 records the stage wall time before and after this change from the `seconds_wall` field of the `wave` lines in the stage metrics log (`wave_line` in metrics.py). The numbers go into the task-7 record, so the effect of the hint change is planned to be checked.
- The `ignored-done:` check and the Vibe recursive-read form are described in the pipeline module doc (docs/modules/pipeline.md, section Later-clear-7).
- The bare redirect target of an `ls` or `find` is dropped before the path check, a refused `find` with `-maxdepth` or `-o` names a find example, and `parallel_hint_gap` defaults to `PARALLEL_HINT_GAP_DEFAULT` (0) when the project does not set it; all three are described in docs/modules/pipeline.md, section Later-clear-7.

## Later-clear-12: pins, e2e advisory, acceptance setup (task-4)

- Pinned tests line (task-1): a test file that pins a task's data files is named on its own `Pinned tests:` line. Such a test is counted as listed under Predicted paths without taking a Predicted path slot. The line is read by `_pinned_tests` in plan_pins.py.
- E2E rule advisory (task-2): a ui stage without an end-to-end Done line is an `e2e-advisory:` warning for a finish phase and for a stage of fix tasks, not an error. A ui stage of new work keeps the `e2e:` error. Check: `_advisory_only_e2e` in plan_check_publish.py.
- Acceptance setup (task-3): `acceptance.run` runs the project worktree setup before `acceptance_prep`. The setup runs before any prep or check; the worktree is still removed in the `finally` block.

## Later-clear-16: retry, pick, known-red and docs (task-8)

- Retry from review: a lead's `retry --from review` after a reviewer FAIL reruns the reviewer on the same head; the FAIL no longer asks the lead to decide. Read by `_review_retry_after` in steps_dispatch.py.
- Pick conflicts: a trivial cherry-pick conflict is finished by `_resolve_pick`; a real one aborts and the abort message names one checkout per conflict, shell-quoted. Read by `_unmerged_stages` in worktree_refresh.py.
- Retry note limit: a retry note over `RETRY_NOTE_MAX` is refused with the path rule and the `--note-file` route. Read by `note_rules` in retry_note.py.
- Gate env smoke: the smoke runs only in a repo with a Python project file (`GATE_PROJECT_FILES`). Read by `has_project_file` in preflight.py.
- Known-red gates: `--known-red` accepts a gate name as well as a test id. Read by `_known_red_ids` in branches.py.
- Reviewer ESCALATE: `ESCALATE: none` is no escalation; the guard is shared by every ESCALATE pattern.
- The behaviour is described in docs/modules/pipeline.md, section Later-clear-16.

## Later-clear-22: edit-task pinned field (task-2)

- `cs-plan edit-task --field pinned` writes the `Pinned tests:` line of a task, so a planner or lead can name the pinning test files without editing the task file by hand. The write goes through `set_task_field` in plan_files.py, the same path as the other edit-task fields.
- The behaviour is described in docs/modules/pipeline.md, section Later-clear-12.

## Later-loop: file format, folder lock, map conversion, agent limit (later-loop, task-18)

- Line format `- L42 date [kind] problem | done: check | src: path | from: project`: one line per item keeps the file greppable and mergeable, and a `done:` check lets a batch prove each item is finished without the owner reading it.
- Writes hold an exclusive flock on the open notes folder: two writers in different worktrees and the loop would otherwise race on one file and lose an id.
- Old entries convert through a JSON map file, not a rewrite: each `match` must name exactly one unparsed line, so no old text is changed or lost by a guess, and a line the map does not name stays as it was.
- Agents may run `cs-later add` and `list` only: an agent may file a finding, but closing, blocking, pausing or running the loop stays with the lead, who decides what the batch takes.
- The behaviour is described in docs/modules/later.md, sections C1 and C3.

## Loop queue, features and run notices (loop-queue, task-11)

- Features get a separate subcommand, `queue-feature`, not a new kind of `add`: a feature needs its own brief and runs alone, so it stays a lead-only command that a loop session is refused. Small entries keep `add`.
- One roadmap per project: the queue of a project is one FIFO queue, so the loop never runs two queues for one checkout and the owner reads one order of work.
- The planner reports inside a loop batch, the driver does not: the loop sends the driver's end message, since it knows the batch result. The planner has no batch-level end, so it sends its own end (planned, or plan failed) also inside a batch.
- The behaviour is described in docs/modules/backlog.md, sections C14 and C15, and the run notices in docs/modules/scripts.md.
