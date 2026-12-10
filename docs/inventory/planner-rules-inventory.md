## Files

Scope: agents (19 repo files), practices (32 files: `agent-pipeline/practices/*.md` and `guidelines/`), skills and commands (11 skill `.md` plus 1 command), root files (`.claude/CLAUDE.md`, `agent-pipeline/ORCHESTRATOR.md`), and 2 rows outside the repo (`~/.claude/`). Bytes from `wc -c`. Paths are repo-relative under `.claude/`; the practice rows carry the `agent-pipeline/practices/` prefix here.

| path | bytes | loader | trigger |
|---|---|---|---|
| agent-pipeline/agents/ops.md | 4629 | harness on dispatch by subagent name (model_guard.py:47 reads subagent_type) | on dispatch |
| agent-pipeline/agents/researcher.md | 4723 | same; also named by plan plan_research.py:32 | on dispatch |
| agent-pipeline/agents/publisher.md | 2463 | same | on dispatch |
| agent-pipeline/agents/plan-reviewer.md | 2858 | same | on dispatch |
| agent-pipeline/agents/architect.md | 19927 | same | on dispatch |
| agent-pipeline/agents/architect/rare-rules.md | 12403 | architect.md:55 | on trigger: republish, UI flows, CI parity, content tasks, long tools, hand edits, shared data, raw extractions, release, UI: yes, flags, Plan.md, phase size, owner load |
| agent-pipeline/agents/arch-auditor.md | 8985 | same | on dispatch |
| agent-pipeline/agents/merger.md | 7484 | same | on dispatch |
| agent-pipeline/agents/freshness-auditor.md | 2442 | same | on dispatch |
| agent-pipeline/agents/sec-auditor.md | 9478 | same; severity words cited by verdicts.py:78 | on dispatch |
| agent-pipeline/agents/dev.md | 11984 | same | on dispatch |
| agent-pipeline/agents/dev/rare-rules.md | 4137 | dev.md:24 | on trigger: generated files, regex, wall-clock tests, docs, invisible characters, temp paths, quality run (dev.md:19 public-repo rule) |
| agent-pipeline/agents/tester.md | 6270 | harness on dispatch | on dispatch |
| agent-pipeline/agents/ux-reviewer.md | 9353 | harness on dispatch | on dispatch |
| agent-pipeline/agents/docs-writer.md | 4307 | harness on dispatch | on dispatch |
| agent-pipeline/agents/web-tester.md | 7526 | harness on dispatch | on dispatch |
| agent-pipeline/agents/scout.md | 4927 | harness on dispatch | on dispatch |
| agent-pipeline/agents/reviewer/rare-rules.md | 4296 | reviewer.md:19 | on trigger: regex, fixed-depth paths, docs review, docs, efficiency |
| agent-pipeline/agents/reviewer.md | 9992 | harness on dispatch; escalation_gate.py:61 cites it | on dispatch |
| agent-pipeline/practices/audits.md | 9586 | architect.md:20 (preflight); arch-auditor.md:41; sec-auditor.md:38; audit_format.py:141; extra_tools.py:223; starter_tools.py:3 | on trigger: audit runs, architect preflight |
| agent-pipeline/practices/bash.md | 5297 | briefs.py:60 BASH_NOTE (every role); dev.md:47; reviewer.md:35; scout.md:76; tester.md:18; architect.md:46 | always |
| agent-pipeline/practices/branches.md | 5837 | phases.py:92, phases.py:132 | on trigger: branch/stage code path |
| agent-pipeline/practices/code-nav.md | 6469 | briefs.py:63 NAV; line 11 of arch-auditor (14), architect, dev, freshness-auditor, plan-reviewer, reviewer, scout, sec-auditor (16), tester; retro_numbers.py:129, :138 | always |
| agent-pipeline/practices/coverage.md | 4336 | arch-auditor.md:30; architect.md:74 | on trigger: arch-auditor or architect run |
| agent-pipeline/practices/cpp.md | 2019 | no literal name; arch-auditor.md:19 and sec-auditor.md:21 read `<stack>.md` per stack in scope | on trigger: cpp in audit scope |
| agent-pipeline/practices/docs.md | 793 | none found | never |
| agent-pipeline/practices/driver-runbook.md | 5392 | limits.py:65 (GUIDELINES_RUNBOOK_LINES, written into CLAUDE.md) | on trigger: driver watches or blocks |
| agent-pipeline/practices/gate-selection.md | 1223 | architect.md:47 | on trigger: architect writes Test lines |
| agent-pipeline/practices/js.md | 3523 | extra_tools.py:128; `<stack>.md` at arch-auditor.md:19, sec-auditor.md:21 | on trigger: js audit or extra-tool step |
| agent-pipeline/practices/lead-rules.md | 3120 | limits.py:66 (GUIDELINES_RUNBOOK_LINES) | on trigger: lead changes pipeline |
| agent-pipeline/practices/localdev.md | 4374 | none found (localdev.py:15 names `localdev/profiles/base.md`, a different file) | never |
| agent-pipeline/practices/orch-pipeline.md | 39940 | retro_numbers.py:2 (reference only) | never |
| agent-pipeline/practices/pipeline-backlog.md | 7348 | test_consumer_files.py:42 (test only) | never |
| agent-pipeline/practices/pipeline-dev.md | 12973 | test_consumer_files.py:43 (test only) | never |
| agent-pipeline/practices/pipeline-graph.md | 8022 | test_consumer_files.py:44 (test only) | never |
| agent-pipeline/practices/plan-base-integrity.md | 5810 | test_consumer_files.py:45 (test only) | never |
| agent-pipeline/practices/planner-context.md | 4791 | test_consumer_files.py:47 (test only) | never |
| agent-pipeline/practices/planning.md | 14991 | plan_check.py:393; architect.md:23, :60, :72, :74 | on trigger: architect plan, `cs-plan check` |
| agent-pipeline/practices/plan-review.md | 3784 | none found; limits.py:303 names a report file `plan-review.md` (not this file) | never |
| agent-pipeline/practices/providers.md | 1265 | none found | never |
| agent-pipeline/practices/python.md | 2592 | `<stack>.md` at arch-auditor.md:19, sec-auditor.md:21; test_consumer_files.py:49 (test) | on trigger: python audit |
| agent-pipeline/practices/rust.md | 3152 | `<stack>.md` at arch-auditor.md:19, sec-auditor.md:21; test_consumer_files.py:51 (test) | on trigger: rust audit |
| agent-pipeline/practices/rust-wasm.md | 2802 | test_consumer_files.py:50 (test only) | never |
| agent-pipeline/practices/score.md | 6125 | test_consumer_files.py:52 (test only) | never |
| agent-pipeline/practices/guidelines/base.md | 9813 | CLAUDE.md:10 (`all:` line); limits.py:63, :85; paths.py:21; guidelines.py digest | always |
| agent-pipeline/practices/guidelines/cpp.md | 6296 | guidelines.py digest (language from changed paths) | on trigger: cpp files changed |
| agent-pipeline/practices/guidelines/csharp.md | 6197 | guidelines.py digest; language mapping not verified | on trigger: C# files changed |
| agent-pipeline/practices/guidelines/js.md | 5110 | guidelines.py digest | on trigger: js files changed |
| agent-pipeline/practices/guidelines/python.md | 7094 | CLAUDE.md:9 (`python:` line); guidelines.py digest | on trigger: python files changed |
| agent-pipeline/practices/guidelines/rust.md | 5550 | guidelines.py digest | on trigger: rust files changed |
| agent-pipeline/practices/guidelines/typescript.md | 4658 | guidelines.py digest; language mapping not verified | on trigger: TS files changed |
| agent-pipeline/skills/caveman/SKILL.md | 4409 | skill, frontmatter `name`/`description` | description match; also `@` include in .claude/CLAUDE.md:17 |
| agent-pipeline/skills/caveman/PROVENANCE.md | 443 | none (reference file in skill dir) | read only if a reader opens it |
| agent-pipeline/skills/docx-convert/SKILL.md | 4707 | skill | description match |
| agent-pipeline/skills/google-reviews/SKILL.md | 5434 | skill | description match |
| agent-pipeline/skills/md-to-pdf/SKILL.md | 4495 | skill | description match |
| agent-pipeline/skills/pdf-extract/SKILL.md | 4205 | skill | description match |
| agent-pipeline/skills/youtube-transcript/SKILL.md | 3831 | skill | description match |
| agent-pipeline/skills/project-index/SKILL.md | 1408 | skill | description match; `/project-index` |
| agent-pipeline/skills/frontend-design/SKILL.md | 9390 | skill | description match |
| agent-pipeline/skills/frontend-design/PROVENANCE.md | 461 | none (reference file) | read only if opened |
| agent-pipeline/skills/prepare-repo/SKILL.md | 7941 | skill | description match |
| agent-pipeline/commands/run-feature.md | 2314 | command | explicit `/run-feature` |
| .claude/CLAUDE.md | 3155 | project CLAUDE.md, loaded at session start | always |
| agent-pipeline/ORCHESTRATOR.md | 28964 | not loaded by CLAUDE.md; read on demand (pipeline mode, per CLAUDE rule) | explicit read |
| agent-pipeline/agents/arch-auditor/rare-rules.md | 247 | read on demand by arch-auditor when a rare rule applies | when a rare rule applies |
| agent-pipeline/agents/docs-writer/rare-rules.md | 442 | read on demand by docs-writer when a rare rule applies | when a rare rule applies |
| agent-pipeline/agents/merger/rare-rules.md | 1170 | read on demand by merger when a rare rule applies | when a rare rule applies |
| agent-pipeline/agents/researcher/rare-rules.md | 327 | read on demand by researcher when a rare rule applies | when a rare rule applies |
| agent-pipeline/agents/sec-auditor/rare-rules.md | 709 | read on demand by sec-auditor when a rare rule applies | when a rare rule applies |
| agent-pipeline/agents/web-tester/rare-rules.md | 816 | read on demand by web-tester when a rare rule applies | when a rare rule applies |
| agent-pipeline/practices/pipeline-steps.md | 24165 | named in agent files and read by the lead | when running pipeline steps |
| ~/.claude/CLAUDE.md | 3155 | user CLAUDE.md, loaded at session start | always; `@` include at line 17 |
| ~/.claude/skills/caveman/SKILL.md | 4409 | `@` include target of ~/.claude/CLAUDE.md line 17 | always (expanded) |

- Agents: total of 19 repo files: 154574 bytes (wc -c).
- Agents: ~/.claude/agents holds 12 generated `pl-*.md` files plus copies; they are outside the repo, not listed above.
- Agents: no brief code in agent-pipeline/tools/pipeline/briefs.py names any agent file (grep for agent names and rare-rules: no hit in briefs.py). The loader is the harness dispatch only, as far as the tree shows.
- Practices: agents cite `/root/.claude/practices/...` (installed copy). The repo copy is the source.
- Practices: the practice files cited in `CLAUDE.md` are under `guidelines/`, not the top-level names.
- Skills: loader/trigger wording is from the frontmatter and file names only. I did not read the other parts' conventions, so "as in the other parts" is not verified.
- Skills: repo-root `~/claude-safe/CLAUDE.md` exists; grep finds no `@` include in it. Not a row.
- Skills: not in scope: `~/.claude/ORCHESTRATOR.md` (38869 bytes, same size as repo copy; not compared).

Counts (rest): 16 table rows, complete, nothing partial. Practices: 32 files listed, 0 bodies read.

## Load map (partial)
Partial: I did not read agent bodies in full (budget). Triggers are verified only for architect.md:55, dev.md:19/24, reviewer.md:19. Other "when" conditions are not verified.

- Referenced practices (grep of agent-pipeline/agents, file:line):
  - arch-auditor.md:14,18,19,29,30,41,46: code-nav.md, coverage.md, audits.md, CLAUDE.md
  - architect.md:11,20,23,46,47,60,74: code-nav.md, audits.md, planning.md, bash.md, gate-selection.md, coverage.md
  - dev.md:11,47,114: code-nav.md, bash.md
  - reviewer.md:11,35,119: code-nav.md, bash.md
  - scout.md:11,76: code-nav.md, bash.md
  - sec-auditor.md:16,21,38,43: code-nav.md, audits.md
  - tester.md:11,18: code-nav.md, bash.md
  - freshness-auditor.md:11, plan-reviewer.md:11: code-nav.md
  - reviewer/rare-rules.md:11: bash.md
- Loaded on trigger: rare-rules files as in the Files table above.
- Referenced but never loaded: no verified case. Not checked: coverage.md, planning.md, gate-selection.md, audits.md against the bodies.

ESCALATE: none. Load map trigger column is partial, as stated above. No files edited.

## C2: files over 15000 bytes

Section size = line span from heading to next heading.
- orch-pipeline.md (68800 B, 216 lines). Largest: `## lp-backed script steps` line 129 (43 lines); `## Retro` line 53 (38); `## Big plans (Plan.md with phases)` line 184 (26).
- planning.md (22576 B, 107 lines). Largest: `## Risk and audit effort` line 19 (25); `## Task type, inputs and report tasks` line 44 (13); `## UI and design jobs` line 65 (13).
- pipeline-dev.md (17449 B, 139 lines). Largest: `## Daily commands` line 47 (21); `## Layout` line 5 (16); `## Who edits the pipeline code` line 83 (16).

Counts: 32 files listed, 0 bodies read. I used `wc`, grep and headings only, on 3 files.
Could not find: runtime loaders for docs.md, localdev.md, orch-pipeline.md, plan-review.md, providers.md. The csharp and typescript language mapping in guidelines.py was not read.

Scope (findings): all six named files read in full (architect.md 141 lines, dev.md 129, reviewer.md 127, orch-pipeline.md 216, planning.md 107, pipeline-dev.md 139; all under 300). Paths are repo-relative under `.claude/`. Not partial. Upstream cites: none.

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
- `open-edit:` `plan_rules.py:111`. `webtest:` `plan_rules.py:123`. `generated:` `plan_rules.py:142`. `neg:` `plan_rules.py:186`. `skip-gate:` `plan_rules.py:198`. `prereq:` `plan_rules.py:222`. `cov-test:` `plan_testcmd.py` `check_cov_test`.
- `check_affected_missing` `plan_check_task.py:161`. `check_work_paths` `plan_check_task.py:391`. `check_output_paths` `plan_outputs.py:51`.
- `PLAN_GAP_RE` `steps.py:344`. `NO_FIX_RE` `steps.py:353`. `GATE_FREE_ROUNDS` `configuration/limits.py:128`. `MUTATION_GATE_TIMEOUT_S` `configuration/limits.py:159`. `PREREVIEW_INPUT_TOKENS` `configuration/limits.py:22`. `DEV_CITE_NOTE` `briefs.py:590`. `diff` (public words) `public_words.py:58`.
- Count: 221 literal hits across 75 `.py` files in `agent-pipeline/tools` (grep, not per-symbol).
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
- Unresolved (bare name, not at the path I checked; not searched further): `cmd_guard.py` (orch-pipeline.md:156; not at `agent-pipeline/tools/pipeline/`), `empty_tests.py` (pipeline-dev.md:30; not at `agent-pipeline/tools/`), `audit/taskgates.py` and `audit/qualityrun.py` (orch-pipeline.md:135, :136; not confirmed in the tree).
- `testrun.py` (orch-pipeline.md:134) is bare; the real path is `agent-pipeline/tools/testrun.py`. Not dead.
- Settings keys in pipeline.json: not checked.

## Contradictions
1. dev.md:13 says a file outside predicted paths is "never a reason to return BLOCKED"; dev.md:21 says "If the change needs more files, reply `BLOCKED` naming them." Same file, opposite rules.
2. dev.md:27 says run the full gate set before DONE and always send a `Gates:` line; dev.md:39 says never run a full gate in your own Bash call. orch-pipeline.md:135 says that when task gates are on, the brief asks for neither the full set nor a `Gates:` line.
3. pipeline-dev.md:7 says "master + dev" and "push only master, only on the owner's word"; pipeline-dev.md:81 says master is the only long-lived branch and pushes topic branches and opens PRs.
4. dev.md:13 lists a test-command timeout as a BLOCKED cause; dev.md:45 says an agent tool timeout is never BLOCKED but DONE. Possible ambiguity, not clearly the same case.
5. Minor: architect.md:78 caps reads at 150 lines; dev.md:47 at 200 lines. architect.md:16 says re-run "the lead or run repeats on `model: opus`"; orch-pipeline.md:180 says `cs-plan run` re-runs once on Opus.

DOCS-STALE: none verified. Contradictions above are doc-vs-doc, not checked against code.

## Prepare-repo gaps

Report a6. Read: `prepare()` at `agent-pipeline/tools/pipeline/prepare_repo.py:159` (with helpers `:84-134`, `report()` `:174-181`, `main` `:202-206`), `agent-pipeline/skills/prepare-repo/SKILL.md`, `.notes/later.md` (keyword grep), `.notes/incidents/*` (keyword grep, 0 hits), `configuration/limits.py:36-62`, `configuration/defaults.py`, `configuration/project.py`, `prepare_checks.py:116-140`. Edits: none. Tests: not run.

Status legend: present / partial (config key exists, prepare neither writes nor reports it) / not needed (optional, default is safe) / missing.

| Cand | Status | Evidence | Note |
|---|---|---|---|
| (a) test runner probe | present | `prepare_checks.py:116` `_probe`, `:128` `toolchain_problems` (pytest module probe) | reports only gate tools off PATH and unimportable modules |
| (b) dev_format_cmd, gate names | partial | `defaults.py:136` `dev_format_cmd` (default None); gates read in `project.py:70` | prepare never writes or reports either |
| (c) gates, gates_merge, gates_final | partial | `project.py:25`, `:27` keys; readers `:60`, `:65`, `:70`; `SKILL.md` step 4 says write `gates` | `report()` does not flag empty or missing `gates` |
| (d) ci_drift_ignore | not needed | read in `ci_drift.py:110`; default `configuration/pr_gates.py:21` | optional key, prepare writes nothing |
| (e) launcher, wrapper note | not needed | `defaults.py:138` `launcher` default `""` = no guard; `.notes/run-with-wrapper.md` exists | prepare does not set it |
| (f) .gitignore caches by language | partial | `limits.py:48-53` `LANG_IGNORES` (Python, Node, Rust only); `prepare_repo.py:93-97`, `:163` | no entries for other languages |
| (g) .gitattributes merge=union, linguist-vendored | missing | no hit in `agent-pipeline/tools`, `agent-pipeline/skills`, `scripts`; no `.gitattributes` in repo root (`ls -a`) | |
| (h) docs link gate, docs layout | partial | link gate: `defaults.py:92` `docs_links_cmd`, `:150` key; layout: `limits.py:58-59`, `prepare_repo.py:184-190` | `## Docs` written only when docs folder exists (`:186-188`); no folder created |
| (i) guidelines not in CLAUDE.md | present | `prepare_repo.py:111-118`, `:121-134` (new CLAUDE.md only); `:193-199` reports existing one | existing CLAUDE.md never edited |
| (j) protected_gates, webtest_tools_available | not needed | `plan_rules.py:313-316` (`or []`); `defaults.py:88` default True | prepare neither writes nor reports |
| (k) later.md and retro keys | missing | `.notes/later.md` exists; no retro key in `prepare_repo.py`, `prepare_checks.py`, `defaults.py` (one hit at `defaults.py:88`, comment text not read) | |
| (l) pipeline.json, AUDIT.md, .notes, .work untracked | present | `limits.py:36-45` `PIPELINE_EXCLUDES`; written by `prepare_repo.py:161`, `:84-91` to info/exclude and .gitignore | |
| (m) --check command | missing | argparse at `prepare_repo.py:204-206`: only `--dir`, `--dry-run`, `--add-worktrees` | `report()` at `:174` exists, no flag exposes it alone |

Extra rows from notes:
- X1 docs link tool: lychee not installed, fallback `agent-pipeline/tools/docs_links.py` (`.notes/later.md:13`). Missing: prepare does not check it. Status missing.
- X2 `.coverage.dev.pid*` left in main checkout (`.notes/later.md:37`). `LANG_IGNORES` has only `.coverage` (`limits.py:50`), which does not match suffixed names. Status missing.

Counts: 13 candidates: present 3 (a, i, l), partial 4 (b, c, f, h), not needed 3 (d, e, j), missing 3 (g, k, m). Extras: 2 missing. Incident notes: no prepare-related hit.

DOCS-STALE: `agent-pipeline/skills/prepare-repo/SKILL.md` line 16 names the `/run-stage` wrapper; `.claude/CLAUDE.md` names `/run-feature` for running a planned stage. Which one is current was not verified beyond these two files.

Could not verify: whether `main()` always prints `report()` lines (not read past `:216`); `plan.py`/`wave.py` names in SKILL steps 7-8 (not checked against the tree).

## Global sync
- Installer: `scripts/install-claude-config.sh`. Copy step is `step_claude_config` (line 64): per item runs `claude_config_sync` (line 23, `rsync -a` from checkout `.claude/` into `~/.claude/`), with `--backup --backup-dir=` into `.provision-backup/<UTC stamp>` (lines 71-73).
- Item list: `claude_config_items` (line 38) walks every top-level entry of `.claude/`; skip list at line 19 is `.work logs parked projects bin-host settings.json`. `CLAUDE.md` is not skipped, so it syncs.
- Drift check: `claude_config_drift` (line 30) uses rsync dry run `-n -i -c`; `dry_run_claude_config` (line 88) lists would-be changes.
- `settings.json` is special: `jq` merge (lines 78-81), not a plain copy.
- Direction: one-way, checkout → `~/.claude`. I did not check who calls `step_claude_config`, so I cannot say how often it runs.
- Difference: `cmp` shows `.claude/CLAUDE.md` and `~/.claude/CLAUDE.md` identical (0 diff lines, both 3155 bytes). The two `caveman/SKILL.md` copies have equal size (4409); content not compared.

Counts: 16 table rows; 14 repo files read or sized, 0 contents dumped; 0 files changed.

ESCALATE: none.

## Totals
Bytes per top folder (`wc -c` per file, summed with `python3 -I -c` over `os.path.getsize`):
- agents: 19 files, 154574 bytes (matches the agents part total).
- practices: 32 files, 247717 bytes (`agent-pipeline/practices/*.md` plus `guidelines/`).
- skills: 11 files, 44897 bytes (`agent-pipeline/skills/*/*.md`).
- commands: 1 file, 2314 bytes (`agent-pipeline/commands/run-feature.md`).
- root files: 2 files, 42024 bytes (`.claude/CLAUDE.md`, `agent-pipeline/ORCHESTRATOR.md`). The two `~/.claude/` rows are outside the repo and not summed.

Partial markers (copied as is, not researched):
- `## Load map (partial)` in the agents part: missing agent bodies not read in full; triggers verified only for architect.md:55, dev.md:19/24, reviewer.md:19.
- `Tools layout: ... (partial)` in the findings part (under ## Duplicates): no missing piece stated in the part.
- Prepare-repo `partial` cells are status values, not part-level partial markers; not counted here.
