VERDICT: DONE
C1: this report holds one line per id with its evidence.
L55: DONE - commit be951233 deleted docs/inventory/decision-inputs/* (`git log --diff-filter=D --oneline -- docs/inventory` names be951233; docs/inventory absent from the tree), so no cite can go stale.
L69: DONE - no `done-path`, `DONE_PATH_RE`, `_done_hint`, `_done_paths`, `_done_path_error` in agent-pipeline/tools outside tests (grep exit 1); test_plan_check_test_lines.py and test_plan_check_fix.py pass (2 files, 0 failed).
L70: DONE - same grep clean; plan_problem/plan_finding_fmt carry no done-path kind; tests green.
L71: DONE - same grep clean; plan_fix has no done-path branch; tests green.
L72: DONE - test_plan_done_path_rule.py absent; the two test files pass unedited.
L73: DONE - test_done_line_naming_unlisted_file_is_not_an_error in test_plan_check_test_lines.py passes.
L74: DONE - grep of agent-pipeline/tools finds no importer of the removed names outside tests.
L76: DONE - `gh auth status` exits 0; `gh pr view 184 -R Camarent/claude-safe --json state,mergedAt` returns state MERGED, mergedAt 2026-12-25T18:18:21Z.
L77: DONE - same evidence as L76: gh auth status exit 0 and PR 184 MERGED.
Test: cs-qrun -- scripts/dev.sh test '*test_plan_check_test_lines*' '*test_plan_check_fix*' -> 2 files, 0 failed, 0 skipped.

```json status
{"verdict": "DONE"}
```
