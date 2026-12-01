## Files

Paths are under `.claude/practices/`. Bytes from `wc -c`. Loader = the file or code that names it. "Never" means no runtime loader found in the tree; test-only mentions don't count.

| path | bytes | loader | trigger |
|---|---|---|---|
| audits.md | 9586 | architect.md:20 (preflight); arch-auditor.md:41; sec-auditor.md:38; audit_format.py:141; extra_tools.py:223; starter_tools.py:3 | on trigger: audit runs, architect preflight |
| bash.md | 4353 | briefs.py:60 BASH_NOTE (every role); dev.md:47; reviewer.md:35; scout.md:76; tester.md:18; architect.md:46 | always |
| branches.md | 5837 | phases.py:92, phases.py:132 | on trigger: branch/stage code path |
| code-nav.md | 6469 | briefs.py:63 NAV; line 11 of arch-auditor (14), architect, dev, freshness-auditor, plan-reviewer, reviewer, scout, sec-auditor (16), tester; retro_numbers.py:129, :138 | always |
| coverage.md | 4336 | arch-auditor.md:30; architect.md:74 | on trigger: arch-auditor or architect run |
| cpp.md | 2019 | no literal name; arch-auditor.md:19 and sec-auditor.md:21 read `<stack>.md` per stack in scope | on trigger: cpp in audit scope |
| docs.md | 793 | none found | never |
| driver-runbook.md | 5392 | limits.py:65 (GUIDELINES_RUNBOOK_LINES, written into CLAUDE.md) | on trigger: driver watches or blocks |
| gate-selection.md | 1223 | architect.md:47 | on trigger: architect writes Test lines |
| js.md | 3523 | extra_tools.py:128; `<stack>.md` at arch-auditor.md:19, sec-auditor.md:21 | on trigger: js audit or extra-tool step |
| lead-rules.md | 3120 | limits.py:66 (GUIDELINES_RUNBOOK_LINES) | on trigger: lead changes pipeline |
| localdev.md | 4374 | none found (localdev.py:15 names `localdev/profiles/base.md`, a different file) | never |
| orch-pipeline.md | 68800 | retro_numbers.py:2 (reference only) | never |
| pipeline-backlog.md | 7348 | test_consumer_files.py:42 (test only) | never |
| pipeline-dev.md | 17449 | test_consumer_files.py:43 (test only) | never |
| pipeline-graph.md | 8022 | test_consumer_files.py:44 (test only) | never |
| plan-base-integrity.md | 5810 | test_consumer_files.py:45 (test only) | never |
| planner-context.md | 4791 | test_consumer_files.py:47 (test only) | never |
| planning.md | 22576 | plan_check.py:393; architect.md:23, :60, :72, :74 | on trigger: architect plan, `cs-plan check` |
| plan-review.md | 3784 | none found; limits.py:303 names a report file `plan-review.md` (not this file) | never |
| providers.md | 1592 | none found | never |
| python.md | 2592 | `<stack>.md` at arch-auditor.md:19, sec-auditor.md:21; test_consumer_files.py:49 (test) | on trigger: python audit |
| rust.md | 3152 | `<stack>.md` at arch-auditor.md:19, sec-auditor.md:21; test_consumer_files.py:51 (test) | on trigger: rust audit |
| rust-wasm.md | 2802 | test_consumer_files.py:50 (test only) | never |
| score.md | 6125 | test_consumer_files.py:52 (test only) | never |
| guidelines/base.md | 6944 | CLAUDE.md:10 (`all:` line); limits.py:63, :85; paths.py:21; guidelines.py digest | always |
| guidelines/cpp.md | 6296 | guidelines.py digest (language from changed paths) | on trigger: cpp files changed |
| guidelines/csharp.md | 6197 | guidelines.py digest; language mapping not verified | on trigger: C# files changed |
| guidelines/js.md | 5110 | guidelines.py digest | on trigger: js files changed |
| guidelines/python.md | 7094 | CLAUDE.md:9 (`python:` line); guidelines.py digest | on trigger: python files changed |
| guidelines/rust.md | 5550 | guidelines.py digest | on trigger: rust files changed |
| guidelines/typescript.md | 4658 | guidelines.py digest; language mapping not verified | on trigger: TS files changed |

Notes:
- Agents cite `/root/.claude/practices/...` (installed copy). The repo copy is the source.
- The practice files cited in `CLAUDE.md` are under `guidelines/`, not the top-level names.

## C2: files over 15000 bytes

Section size = line span from heading to next heading.
- orch-pipeline.md (68800 B, 216 lines). Largest: `## lp-backed script steps` line 129 (43 lines); `## Retro` line 53 (38); `## Big plans (Plan.md with phases)` line 184 (26).
- planning.md (22576 B, 107 lines). Largest: `## Risk and audit effort` line 19 (25); `## Task type, inputs and report tasks` line 44 (13); `## UI and design jobs` line 65 (13).
- pipeline-dev.md (17449 B, 139 lines). Largest: `## Daily commands` line 47 (21); `## Layout` line 5 (16); `## Who edits the pipeline code` line 83 (16).

Counts: 32 files listed, 0 bodies read. I used `wc`, grep and headings only, on 3 files.
Could not find: runtime loaders for docs.md, localdev.md, orch-pipeline.md, plan-review.md, providers.md. The csharp and typescript language mapping in guidelines.py was not read.
