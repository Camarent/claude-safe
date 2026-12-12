---
paths: [agent-pipeline/tools/tests/]
summary: unit tests of the pipeline tools under agent-pipeline/tools, run by scripts/dev.sh through ptest.py
---
# tests

## Purpose
The test suite for the pipeline code in `agent-pipeline/tools/`. `scripts/dev.sh test`/`cov` run it in parallel through [ptest.py](../../agent-pipeline/tools/ptest.py) (one test file per process); `scripts/dev.sh pytest` runs it serially; `scripts/dev.sh itest` runs the opt-in `integration/` tests against a real project (`PIPELINE_PROJECT_DIR`).

## Public surface
- `agent-pipeline/tools/ptest.py:154` `unmatched_patterns` - a run whose test pattern matches no file fails, so a renamed or deleted test file cannot pass silently.
- `agent-pipeline/tools/tests/conftest.py:53` `pytest_configure` - sets the session scratch `TMPDIR`, the git-quiet env (`gc.auto=0`, `maintenance.auto=false`) and the suite env (`PIPELINE_NO_LEADS`, `LOCALDEV_HOME`); all restored in `pytest_unconfigure` (conftest.py:66). Nothing is set at import time.
- `agent-pipeline/tools/tests/conftest.py:80` `_scratch_tmpdir` (autouse fixture) - each test gets its own dir under the per-xdist-worker session dir, removed on teardown even when the test fails; the session dir is removed in `pytest_sessionfinish` (conftest.py:94).
- `agent-pipeline/tools/tests/test_suite_hygiene.py:95` `scan_tree` / `:70` `scan_source`; `SuiteHygieneTest.test_tree_has_no_offenders` (test_suite_hygiene.py:104) fails the suite on import-time `os.environ` writes, imports of other `test_*` modules, or listing the shared temp dir (`/tmp`, `tempfile.gettempdir()`).
- `agent-pipeline/tools/tests/support/` - the only place for shared test helpers, imported as `tests.support.*`: `task_gates.py` (`ev`, `dev`, `done`, `gate`, `gate_rep`, `_SeqBase`), `pr_steps.py` (`Base`), `gitrepo.py` (`git`, gitrepo.py:6), `tmpdirs.py` (`tracked_mkdtemp`, tmpdirs.py:28 - temp dirs removed when the calling test ends; `SHORT_SOCK_BASE`, tmpdirs.py:10), plus `acceptance.py`, `binaries.py` (`requires_binary` skip decorator, binaries.py:13), `fake_lsp.py` (stdlib fake LSP server), `feature_driver.py` (wave.py feature scenarios), `gate_record.py`, `gates_merge.py`, `graph_units.py`, `no_fix_webtest.py`, `project.py` (synthetic project fixtures), `release_generic.py`, `report_tasks.py`, `orch_harness.py`, `timing.py` and others.
- `agent-pipeline/tools/tests/isolated.py:12` `isolate_cwd(case)` - runs a test in a fresh empty temp dir as cwd with the hook-guard check mocked, so tests never read the caller's repo state.
- `agent-pipeline/tools/tests/test_per_file_pass.py:49` `check_fragment` - per-file pass guard: validates one `docs/inventory/test-pass/batch-NN.md` fragment against the frozen manifest (`:10` `MANIFEST` = `docs/inventory/test-pass/batches.md`, `:13` `BATCH_COUNT = 17`, `:12` `VERDICTS` = keep/change/merge/delete); `ManifestTest`/`FragmentSetTest`/`FragmentGuardTest` (test_per_file_pass.py:86,101,117) fail the suite on a missing fragment or an undecided, unknown-verdict, duplicate or out-of-batch row. The aggregated verdicts land in [decisions.md](../decisions.md).
- `agent-pipeline/tools/ptest.py` `shuffle_seed` and `select_files` - `--shuffle[=SEED]` runs the files in a random order; the seed is printed first and a bare `--shuffle` draws one. The seed sets the order only, never the selected set (`test_ptest_shuffle.py`).
- `agent-pipeline/tools/tests/test_public_words_rules.py:18` `PublicWordsRulesTest` - the rule hits of the public-words gate: a root-home path outside the one allowed directory fails unless the file is allow-listed; a home-path hits in every file; a token whose sha256 hex is a configured digest is a private-name hit (a token inside a longer token is not) and never carries the name; a tracked file under a configured internal-path prefix is a record with empty text; a skipped file is not scanned. Repo-level guards: `test_public_words_repo.py` (`T`, :35); baseline script behavior: `test_public_words_baseline_script.py` (`PublicWordsBaselineScriptTest`, :20).

## Key files
- `agent-pipeline/tools/tests/conftest.py` - session/worker/test scratch TMPDIR and suite env, all set in hooks, never at import time.
- `agent-pipeline/tools/tests/test_suite_hygiene.py` - AST hygiene guard over every `test_*.py` in the tree.
- `agent-pipeline/tools/tests/support/` - shared helpers; cross-test imports of `test_*` modules are forbidden.
- `agent-pipeline/tools/tests/isolated.py` - cwd isolation helper.
- `agent-pipeline/tools/tests/test_per_file_pass.py` - guard of the frozen per-file manifest and the 17 batch fragments.
- `docs/inventory/test-pass/` - frozen test-file manifest (`batches.md`, 658 files in 17 batches) and the per-batch verdict fragments; aggregated in `docs/decisions.md`.
- `agent-pipeline/tools/tests/test_ptest_shuffle.py` - guard of the ptest `--shuffle` option: the seed sets the file order, the selected set stays the same.
- Plan-hardening tests: `test_plan_limit_rule.py` (the one task-limit rule), `test_plan_test_autofix.py` (Test-line autofix), `test_plan_convert.py` (stage to phases), `test_plan_backup.py` (replan backup), `test_plan_gap_keys.py` and `test_plan_gap_repeat.py` (gap keys and repeat check), `test_plan_brief_rules_text.py` and `test_plan_check_brief_rules.py` (planner brief rules), `test_plan_acceptance_none.py` (the `- none:` acceptance form), `test_plan_outputs_abs.py` (report Outputs paths), `test_write_guard_outputs.py` (report writes), `test_testrun_changed.py` (changed-test runner by file type).
- `agent-pipeline/tools/tests/fixtures/`, `agent-pipeline/tools/tests/integration/` - static fixtures and the opt-in real-project tests.

## Invariants and gotchas
- No `os.environ` writes at test-module import time (conftest owns the env); enforced by test_suite_hygiene.py.
- Test files never import other `test_*` modules; shared code goes in `tests/support/`.
- Tests never list the shared temp dir (`/tmp`, `tempfile.gettempdir()`); each test's `TMPDIR` is its own scratch dir, cleaned on teardown. Temp dirs created outside it must go through `support/tmpdirs.py` (`tracked_mkdtemp`), because AF_UNIX socket paths break past 108 bytes under a deep worktree TMPDIR (`SHORT_SOCK_BASE`).
- ptest runs one file per process and fails on unmatched patterns; a broken module under test makes the run red.
- Leftover-process rule: `pytest_sessionfinish` in conftest.py fails the session when a child process it started is still alive. `install_start_recorder` in `tests/support/child_leak.py` records the pid of each child this process starts (Popen, fork, posix_spawn), and `live_children(started=started_pids())` lists only those, so an adopted orphan of another run is never reported. A test that runs under unittest, where conftest does not run, installs the recorder itself. An xdist controller skips the check; each worker checks its own children. No setting is read: a repo gets the same rule with any settings. A leftover child is named by pid and command line in the failure output.
- Home guard relink: `home_guard_relink()` in ptest.py reads the `home_guard_relink` setting, a map from a launcher path below `$HOME` to the fnmatch glob of the link targets an updater may relink it to. The default in `HOME_GUARD_RELINK_DEFAULT` (defaults.py) maps `.local/bin/claude` to `.local/share/claude/versions/*`. A repo without the key in pipeline.json gets that default, because `project()` overlays pipeline.json on PROJECT_DEFAULTS. A relink is accepted only when the launcher is a symlink before and after and its new target matches the glob (`relink_accepted`). Any other change, such as a content change, a removal, or a relink to another target, still fails the run. Setting the key to an empty map refuses every relink.

## Depends on / used by
- Depends on: the code under test in `agent-pipeline/tools/`, [ptest.py](../../agent-pipeline/tools/ptest.py), pytest and pytest-xdist, `scripts/dev.sh`.
- Used by: `scripts/dev.sh test|pytest|cov|itest`, [scripts/pr-gate.sh](../../scripts/pr-gate.sh), [scripts/image_test.sh](../../scripts/image_test.sh); listed in [ARCHITECTURE.md](../ARCHITECTURE.md) under "Build and test commands".
