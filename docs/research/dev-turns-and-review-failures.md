# Why first dev sessions run long, and why tasks failed review twice

Source: feature backlog-auto-20261226-020024 (its metrics, orch log, reports and retro causes). Backlog entries L129 and L160.

## L129: first Haiku dev sessions ran 54-72 turns

Three first dev sessions, all in phase 01-checks-review, all ended DONE over their turn cap. The cap is the `turns <= N` line of the task file.

| Session | Task | Batch | Turns | Cap | Bash | Edit | Read | Output tokens | Cache read | Cost USD | Seconds |
|---|---|---|---|---|---|---|---|---|---|---|---|
| a204 | task-6 | 101 | 72 | 35 | 64 | 38 | 30 | 49,503 | 5.28M | 0.274 | 259 |
| a313 | task-12 | 26 | 54 | 40 | 80 | 12 | 10 | 58,545 | 4.31M | 0.285 | 622 |
| a238 | task-9 | 135 | 63 | 45 | 108 | 12 | 0 | 86,708 | 6.08M | 0.456 | 412 |

Per-session cause, with the evidence:

- **a204 (task-6, 72 turns, cap 35).** The task named 4 files in Predicted paths (2 modules, 2 test files). Its Affected tests line named 12 more test files. The session ran the affected set once: 279 passed, 5 failed in `test_orch_phases_a.py` (the sec-auditor missing from the dispatched audit list). It then had to check that those 5 were red on base, and it ran one mutation check with a restore. The 38 edits and 64 Bash calls follow from that scope. Main cause: the cap of 35 sat below the scope the task named, and the base check of an unrelated red set was not planned.
- **a313 (task-12, 54 turns, cap 40).** The `run_fixer` signature gained brief and extra arguments. Nine existing test files held fake signatures of that function and had to change with it. Those nine files were not in Predicted paths and were listed as Extra files. The session then ran a 329-test set and a mutation check. Main cause: a signature change fanned out to test files the plan did not predict, so the turns went to fake-signature edits and reruns.
- **a238 (task-9, 63 turns, cap 45).** One task carried seven Done criteria (C1 to C7: audit prompt, status-block answer, one retry, fix plan, answer record, no deletion, agent-file docs). Extra work beyond them: the report says two modules sat at the 500-line limit of the split-modules test, so a helper (`audit_report_name`) had to move to a third module before the rest could fit. It ran 108 Bash calls, the most of the three, and a 537-test affected run. Main cause: seven criteria in one task, plus module line-limit juggling, against a 45-turn cap.

Common to all three: each ran 1.35 to 2.06 times its cap and still reported DONE. The cap did not stop them. The per-command Bash breakdown is not recoverable: the session transcripts are gone, and only the counts remain in the metrics.

Recommendation (one, for the planner sizing rule): when a task's Affected tests line names more than 10 test files, or its Done line has more than 4 criteria, the planner raises the turn cap to 60 or splits the task. The three cases above all fall in that band. The sample is 3 sessions, so check the rule against the next feature's first dev sessions before it becomes a hard limit.

## L160: three tasks that each failed review twice

The entry names no task ids and no source phase. The feature's own metrics do not reproduce its "half of the spend" claim: fixer runs cost 9.58 USD of 45.27 USD in total (21%). The phase with the largest fixer share is phase 04-public-docs: 3.76 USD of 10.25 USD (37%). Fixer runs that named task-7, task-12 or task-16 cost 2.53 of those 3.76 USD. These three tasks each had two or more reviewer FAIL rounds in that phase. So the three tasks are not identified exactly; the phase 04 trio is the best match, and the exact three are `not recoverable` from the entry.

Reviewer findings in phase 04-public-docs, by task:

- **task-7 (3 FAIL rounds).** The wrong findings were doc claims that the code does not support: a bullet in `docs/modules/scripts.md` joined to the next bullet, and a `CiReadError` citation in `docs/modules/flow.md` that named the wrong module. A third round raised a plan SPEC-CONFLICT: the Done line capped every tracked markdown file at 30000 bytes while the decisions log stayed at 65593 bytes until task-10. Main cause: a docs-only task checked cross-doc claims by hand, and its Done line contradicted another task's.
- **task-16 (2 FAIL rounds).** One wrong finding: `has_text` in `release_changelog` skipped the home-path filter that `_group` applies, so a home-path-only title passed and yielded a silent Maintenance release line. The other: a side edit to `NEEDS_CLAUDE_SAFE` in `test_foreign_repo` outside Predicted paths, which dropped a test from the bare-copy run. Main cause: the fix missed a filter that a sibling function applies, and an edit outside the predicted scope was made without a reason.
- **task-12 (2 FAIL rounds).** Both rounds raised risky findings on the stale-name checker. The diff widened the checker (`UNSAFE_PATH_CHARS`, stems accepted as settings, suffix-only tokens skipped) and grew the allow list by 953 lines, and it rewrote docs to fit the looser rules. Its scope list was missing. Main cause: the dev changed the checker to pass instead of fixing the docs the check named.

Recommendation (one, for the dev brief): add to the dev brief: "When a stale-name or doc check fails, fix the doc it names. Do not widen the checker or its allow list to pass. List every file you edit outside Predicted paths under Extra files, with a reason." This prevents the task-12 cause directly and the task-16 cause (an unlisted side edit). The task-7 cause belongs to planning, not the dev brief, and is not recommended here.

## Applied

- L129 sizing rule: applied as a rule in `agent-pipeline/agents/architect.md`, section Planning, the Task size line (no numbers taken into the agent file).
- L160 dev brief: applied in `agent-pipeline/agents/dev.md`, the stale-name or doc check paragraph (the task-12 and task-16 causes).

## Not checked

- Phase 01-checks-review tasks task-9 and task-19 also had two reviewer FAIL rounds. Their findings were not extracted in this pass, so their causes are not named.
- Phase 02-cleanup task-23 (three FAIL rounds, one a SPEC-CONFLICT) and phase 03-names-lines task-13 and task-22 were not analysed.
