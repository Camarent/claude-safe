Scope: all six named files read in full (architect.md 141 lines, dev.md 129, reviewer.md 127, orch-pipeline.md 216, planning.md 107, pipeline-dev.md 139; all under 300). Paths are repo-relative under `.claude/`. Not partial. Upstream cites: none.

## Duplicates
Counts: 7 duplicate clusters, 3 of them identical blocks.
- Caveman block, same 7 rules + break list: architect.md:85-141, dev.md:50-112, reviewer.md:55-117.
- E1-E4 escalation ladder, same wording: dev.md:51-55, reviewer.md:56-60, orch-pipeline.md:175-178 (architect.md:16 summarises it). `test_escalation_docs.py` checks the wording.
- Denied command forms, identical list: dev.md:32-37, reviewer.md:40-45.
- "Bash rules:" line: architect.md:45, dev.md:39, reviewer.md:47.
- Test-run rule (`cs-qrun --`, no `| tail`/`| head`): dev.md:41, reviewer.md:49, architect.md:83.
- Lint/clippy suppression rule: dev.md:15, reviewer.md:35, planning.md:9.
- Soft scope (Predicted paths are not a fence): architect.md:52, dev.md:13, reviewer.md:29, orch-pipeline.md:137.
- Research trigger table, identical rows: architect.md:39-42, planning.md:51-54.
- Plan-check rules repeated in architect.md and planning.md: pins (architect.md:54 / planning.md:79), docs-count (architect.md:54 / planning.md:80), qrun-op (architect.md:54 / planning.md:37), testban (architect.md:53 / planning.md:36), shared-file (architect.md:59,64 / planning.md:31,39 / orch-pipeline.md:93-95), affected tests (architect.md:65 / planning.md:32), open decisions (architect.md:67 / planning.md:34), done counts (architect.md:68 / planning.md:35), task size 25 (architect.md:61 / planning.md:29).
- Time-based tests rule: architect.md:66, pipeline-dev.md:128.
- Public-words gate: pipeline-dev.md:99-104, orch-pipeline.md:215-216, planning.md:89.
- Tools layout: pipeline-dev.md:11-19 and orch-pipeline.md:210-213 (partial).

## Enforced by script
Each rule file cites the check that enforces it. Verified symbols:
- `regex-anchor:` `plan_regex_clause.py:84`. `qrun-op:` `plan_testcmd.py:119`. `testban:` `plan_testcmd.py:103`.
- `shared-file:` `plan_lint.py:56`. `test-env:` `plan_lint.py:110`. `ux-vars:` `plan_lint.py:128`.
- `pins:` `plan_pins.py:56`. `docs-count:` `plan_docs_counts.py:21`. `research-hint:` `plan_research_hint.py:19`.
- `open-edit:` `plan_rules.py:111`. `webtest:` `plan_rules.py:123`. `generated:` `plan_rules.py:142`. `neg:` `plan_rules.py:186`. `skip-gate:` `plan_rules.py:198`. `prereq:` `plan_rules.py:222`.
- `check_affected_missing` `plan_check_task.py:161`. `check_work_paths` `plan_check_task.py:391`. `check_output_paths` `plan_outputs.py:51`.
- `PLAN_GAP_RE` `steps.py:344`. `NO_FIX_RE` `steps.py:353`. `GATE_FREE_ROUNDS` `configuration/limits.py:128`. `MUTATION_GATE_TIMEOUT_S` `configuration/limits.py:159`. `PREREVIEW_INPUT_TOKENS` `configuration/limits.py:22`. `DEV_CITE_NOTE` `briefs.py:590`. `diff` (public words) `public_words.py:58`.
- Count: 221 literal hits across 75 `.py` files in `.claude/tools` (grep, not per-symbol).
- Not confirmed: `cite-missing:` (no hit in the 10 plan_* files searched), `unguarded_names` (not seen in first 40 hits), `dev.sh` gate lines.

## Incident text
- pipeline-dev.md:117-120 `## Lesson: agent cwd must be the tree it edits`; story at :118 ("What happened:").
- pipeline-dev.md:122-129 `## Lesson: red base gates and nested course repos`; story at :123-124.
- pipeline-dev.md:131-134 `## Lesson: a missing hook binary on Edit or Write must fail open`; story at :132 (dated 2026-11-24).
- pipeline-dev.md:136-139 `## Lesson: UI jobs need a grounded process`; story at :137.
- pipeline-dev.md:111 `Rework path note`: "task-12 rule" (history reference).
- orch-pipeline.md:157 `(2026-11-03)` in the classifier/gate sentence.
- orch-pipeline.md:174 `removed 2026-11-17`.
- orch-pipeline.md:180 `(owner 2026-11-08)`.
- orch-pipeline.md:207 `(backlog 89)`.
- planning.md:82 heading `## Backlog-2 plan checks`; entries :84-89 are rules.

## Dead refs
Checked by `ls`/Glob. Nothing missing among these:
- Agent files: `architect/rare-rules.md`, `dev/rare-rules.md`, `reviewer/rare-rules.md`, `docs-writer.md` exist.
- Practices: `gate-selection`, `planner-context`, `coverage`, `audits`, `bash`, `branches`, `code-nav`, `pipeline-graph`, `pipeline-backlog` exist. `EXTRA-TOOLS.md` exists.
- Tools and tests: `prepare_repo.py`, `ux_flows.py`, `public_words.py`, `public_words_baseline.py`, `ui_inventory_check.py`, `sync_caveman.py`, `cmdindex.py`, `commit.py`, `ops_steps.py`, `plan_check_task.py`, `plan_lint.py`, `plan_rules.py`, `test_stage_sequence.py`, `test_hook_commands.py`, `test_escalation_ladder.py`, `test_escalation_docs.py`, `test_agent_frontmatter.py`, `test_agent_model_tables.py`, `test_entry_shims.py`, `support/timing.py` exist.
- Other: `docs/public-words-baseline.txt`, `docs/headless-session-logs.md`, `parked/MANIFEST.md`, `paths.json`, `AUDIT.md`, `.github/workflows/ci.yml`, `scripts/dev.sh`, `release.sh`, `host_agents.py`, `sync-claude-config.sh` exist.
- Unresolved (bare name, not at the path I checked; not searched further): `cmd_guard.py` (orch-pipeline.md:156; not at `.claude/tools/pipeline/`), `empty_tests.py` (pipeline-dev.md:30; not at `.claude/tools/`), `audit/taskgates.py` and `audit/qualityrun.py` (orch-pipeline.md:135, :136; not confirmed in the tree).
- `testrun.py` (orch-pipeline.md:134) is bare; the real path is `.claude/tools/testrun.py`. Not dead.
- Settings keys in pipeline.json: not checked.

## Contradictions
1. dev.md:13 says a file outside predicted paths is "never a reason to return BLOCKED"; dev.md:21 says "If the change needs more files, reply `BLOCKED` naming them." Same file, opposite rules.
2. dev.md:27 says run the full gate set before DONE and always send a `Gates:` line; dev.md:39 says never run a full gate in your own Bash call. orch-pipeline.md:135 says that when task gates are on, the brief asks for neither the full set nor a `Gates:` line.
3. pipeline-dev.md:7 says "master + dev" and "push only master, only on the owner's word"; pipeline-dev.md:81 says master is the only long-lived branch and pushes topic branches and opens PRs.
4. dev.md:13 lists a test-command timeout as a BLOCKED cause; dev.md:45 says an agent tool timeout is never BLOCKED but DONE. Possible ambiguity, not clearly the same case.
5. Minor: architect.md:78 caps reads at 150 lines; dev.md:47 at 200 lines. architect.md:16 says re-run "the lead or run repeats on `model: opus`"; orch-pipeline.md:180 says `cs-plan run` re-runs once on Opus.

DOCS-STALE: none verified. Contradictions above are doc-vs-doc, not checked against code.
