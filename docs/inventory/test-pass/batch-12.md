| path | verdict | reason | tests-checked |
| --- | --- | --- | --- |
| agent-pipeline/tools/tests/test_pyproject_entry_points.py | keep | 5 tests pin pyproject metadata, script wrappers and entry-point imports, incl. a seeded-mutation test | 5 tests |
| agent-pipeline/tools/tests/test_qrun.py | keep | 22 tests assert exit codes and parsed node/rust/unittest/pytest summaries, not echoes | 22 tests |
| agent-pipeline/tools/tests/test_qrun_env.py | keep | env root, bytecode flag and subreaper asserts; cleanup via try/finally and addCleanup | 3 tests |
| agent-pipeline/tools/tests/test_qrun_fakes.py | keep | 26 tests drive qrun through fake commands and assert rc and summary lines | 26 tests |
| agent-pipeline/tools/tests/test_qrun_postgres.py | keep | 9 tests cover instance lifecycle incl. timeout kill and shared deadline | 9 tests |
| agent-pipeline/tools/tests/test_qrun_prune.py | keep | prune tests assert the exact kept log sets under fresh/old caps | 7 tests |
| agent-pipeline/tools/tests/test_qrun_ptest.py | keep | ptest rewrite rules and gate timeout limits asserted on real command lines | 11 tests |
| agent-pipeline/tools/tests/test_qrun_skips.py | keep | skip exit-3 paths use fake runners with seeded output; summary parser unit-tested | 6 tests |
| agent-pipeline/tools/tests/test_qrun_sweep.py | keep | dead-owner sweep and log cap assert directory contents, live pids kept | 9 tests |
| agent-pipeline/tools/tests/test_qrun_tmpbase.py | keep | scratch-base fallback asserted via child TMPDIR; short /tmp base needed for path cap, removed by addCleanup | 5 tests |
| agent-pipeline/tools/tests/test_qualityrun.py | keep | changed-line filtering and per-tool runs asserted on seeded findings and configs | 11 tests |
| agent-pipeline/tools/tests/test_qualityrun_matches.py | keep | both tests assert the './' strip and suffix match rule | 2 tests; mutation: dropped removeprefix("./") in qualityrun.matches, test_dot_slash_prefix_is_stripped FAILed, reverted |
| agent-pipeline/tools/tests/test_rare_rules_release.py | keep | rule text pinned and tied to title_level behaviour on real config | 3 tests |
| agent-pipeline/tools/tests/test_readme_safety.py | keep | Safety needles and decisions entry pinned as text artifacts under test | 3 tests |
| agent-pipeline/tools/tests/test_readme_sections.py | keep | required headings and invented-name lines asserted, with a seeded missing-heading case | 3 tests |
| agent-pipeline/tools/tests/test_red_base_preflight.py | keep | 21 tests cover gate grouping, markers and flag rejection on seeded repos | 21 tests |
| agent-pipeline/tools/tests/test_registry_files.py | keep | registry overlap rule asserted as problems on seeded tasks | 5 tests |
| agent-pipeline/tools/tests/test_related_files.py | keep | grouping, caps and cache asserted through the related-files helper | 7 tests |
| agent-pipeline/tools/tests/test_release_branch.py | keep | 21 tests cover main/master/explicit/origin-head detection and fallbacks | 21 tests |
| agent-pipeline/tools/tests/test_release_cfg.py | keep | defaults, validation errors, tag pattern and title levels asserted | 10 tests |
| agent-pipeline/tools/tests/test_release_changelog.py | keep | section grouping and insert position asserted on exact strings | 5 tests |
| agent-pipeline/tools/tests/test_release_files.py | keep | version-file set/current/count rules asserted incl. decoys and Blocked paths | 9 tests |
| agent-pipeline/tools/tests/test_release_generic.py | keep | due-level and tag-pattern flows run end to end in a seeded git repo | 9 tests |
| agent-pipeline/tools/tests/test_release_notes.py | keep | start-tag selection and extra-workflow notes asserted against real tags | 9 tests |
| agent-pipeline/tools/tests/test_release_selfcfg.py | keep | repo's own release section pinned, decoy line excluded, seeded unanchored-pattern Blocked | 4 tests |
| agent-pipeline/tools/tests/test_release_steps.py | keep | 46 tests drive bump/release/land on seeded repos asserting notes, tags and calls | 46 tests |
| agent-pipeline/tools/tests/test_release_template.py | keep | workflow wait ordering and template helper findings asserted | 7 tests |
| agent-pipeline/tools/tests/test_release_title_seam.py | keep | fallback title and version-bump/release seam asserted end to end | 3 tests |
| agent-pipeline/tools/tests/test_remit_split.py | keep | older/roadmap/out-of-remit splits asserted, plus import-cycle freedom via subprocess | 6 tests |
| agent-pipeline/tools/tests/test_repo_gate_hits.py | keep | clean-repo scan paired with a seeded decoy so a no-op finder would fail | 3 tests |
| agent-pipeline/tools/tests/test_repo_null.py | keep | repo autodetect and code-context handoff asserted with mocked env | 2 tests |
| agent-pipeline/tools/tests/test_report_path.py | keep | report copy/merge rules asserted incl. verdict-line and role cases | 8 tests |
| agent-pipeline/tools/tests/test_report_preflight.py | keep | 27 tests cover Done-line rules and step sequencing on seeded reports | 27 tests |
| agent-pipeline/tools/tests/test_report_tasks.py | keep | 24 tests assert task parsing and report rows on seeded briefs | 24 tests |
| agent-pipeline/tools/tests/test_republish_recipe.py | keep | recipe generation rules asserted incl. path-escape refusal | 12 tests |
| agent-pipeline/tools/tests/test_requests_take.py | keep | dispatch/reject/budget rules asserted on seeded request files | 8 tests |
| agent-pipeline/tools/tests/test_research_apply.py | keep | 13 tests cover apply verdicts, idempotent rerun and worktree safety on seeded reports | 13 tests |
| agent-pipeline/tools/tests/test_research_brief_cite.py | keep | tombstone only: test removed in task-16, no behaviour left to judge; file kept so the manifest stays valid | 0 tests |
| agent-pipeline/tools/tests/test_research_kind.py | keep | task_type/task_outputs header parsing asserted on literal briefs | 5 tests |
