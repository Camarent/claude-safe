# Early plan timing: planning time of every recorded phase

Research for L124 (plan the next phase while the current one finishes). Question: how long does planning take per phase, and is it over 300 seconds?

## Scope

- Work folder: the `.work` folder of the main checkout (first entry of `git worktree list`, read only).
- 115 feature folders. 87 phases are recorded: each has a `context` or `phase-size` event, and a folder under `phases/`. One row per recorded phase below.
- Feature folders without a `phases/` folder and their phases are not in the table: no phase record exists.
- Times are UTC. `n/r` means not recorded; the last column gives the cause.

## Sources

- `context` and `phase-size` events of the `metrics.jsonl` files of each feature folder (feature level, `audits/`, and `phases/`).
- `session`, `gate_cmd` and `plan-step` events of the same `metrics.jsonl` files (the `architect`, `test` and `check`/`plan-review` parts).
- `dispatch` events of each phase `orch.jsonl` (the first dispatch).
- Driver and loop logs (`driver.log`, `loop.log` of the work folder): read. They hold run-status lines (launch, refusal, relaunch, context-high notices, preflight) with no per-phase timestamps, so no column uses them. The columns rest on the `metrics.jsonl` and `orch.jsonl` events above.

## Definitions

- Phase start: `context` event time minus its `secs_total` (the context build).
- Start to dispatch: phase start to the first `dispatch` event of the phase `orch.jsonl`. This includes any wait between planning and dispatch.
- Context to phase-size: `context` event to `phase-size` event. This is the planning-only span.
- Parts (context, architect, checks, test run, review): summed events inside the window from phase start to first dispatch. `unattributed` is the rest.

## Findings

- 72 of 87 phases have a start-to-dispatch figure; 53 of those are over 300 seconds.
- Parts: only `context` is recorded per phase. `architect`, `checks`, `test run` and `review` are `n/r` for every phase. The planning sessions and `plan-step` events are logged once, at feature startup, before the first phase `context` event, so they fall outside each window. Example: 01-fixes of the current feature has architect sessions of 53.8 s and 185.3 s logged at its startup.
- Start to dispatch is not planning only: `pipeline-addendum` 03-docs-gates has phase-size 218 s after context but first dispatch 10636 s after start. Most of that is a wait.
- `retro-m25` 05-code-quality has no `phase-size` event: context to phase-size is `n/r`.
- 15 finish phases have no `context` event: start is `n/r`; their first dispatch is still listed.
- `public-image` 04-front-door has a `context` event of 6819 s: context build time is recorded as is.

## Table

| feature | phase | start (UTC) | first dispatch (UTC) | start to dispatch s | context s | architect s | checks s | test run s | review s | unattributed s | context to phase-size s | not recoverable |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| backlog-auto-20261226-020024 | 01-checks-review | 2026-12-26 02:12:13 | 2026-12-26 02:48:57 | 2204 | 9 | n/r | n/r | n/r | n/r | 2195 | 819 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261226-020024 | 02-cleanup | 2026-12-26 06:08:05 | 2026-12-26 06:28:35 | 1229 | 9 | n/r | n/r | n/r | n/r | 1220 | 993 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261226-020024 | 03-names-lines | 2026-12-26 10:25:12 | 2026-12-26 10:45:35 | 1223 | 13 | n/r | n/r | n/r | n/r | 1210 | 1087 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261226-020024 | 04-public-docs | 2026-12-26 18:44:59 | 2026-12-26 19:00:26 | 927 | 13 | n/r | n/r | n/r | n/r | 914 | 727 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261226-020024 | 05-sandbox | 2026-12-27 00:22:43 | 2026-12-27 00:31:25 | 522 | 10 | n/r | n/r | n/r | n/r | 512 | 439 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261226-020024 | 06-finish | n/r | 2026-12-27 02:49:42 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| backlog-auto-20261227-043626 | 01-engine | 2026-12-27 04:48:55 | 2026-12-27 05:14:40 | 1545 | 14 | n/r | n/r | n/r | n/r | 1531 | 796 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261227-043626 | 02-plans | 2026-12-27 13:18:45 | 2026-12-27 13:41:51 | 1386 | 12 | n/r | n/r | n/r | n/r | 1374 | 1156 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261227-043626 | 03-finish | n/r | 2026-12-27 18:00:12 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| backlog-auto-20261228-015606 | 01-fixes | 2026-12-28 02:08:22 | 2026-12-28 02:28:23 | 1202 | 11 | n/r | n/r | n/r | n/r | 1191 | 934 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261228-015606 | 02-speed | 2026-12-28 05:41:42 | 2026-12-28 06:21:48 | 2406 | 10 | n/r | n/r | n/r | n/r | 2396 | 1012 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261228-015606 | 03-early-plan | 2026-12-29 13:31:37 | 2026-12-29 13:44:15 | 758 | 9 | n/r | n/r | n/r | n/r | 749 | 588 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261228-184133 | 01-pipeline | 2026-12-28 18:46:26 | 2026-12-28 19:03:21 | 1015 | 13 | n/r | n/r | n/r | n/r | 1002 | 695 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261228-184133 | 02-baselines | 2026-12-28 21:52:26 | 2026-12-28 22:11:43 | 1157 | 9 | n/r | n/r | n/r | n/r | 1148 | 882 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261228-184133 | 03-suppressions | 2026-12-29 07:18:05 | 2026-12-29 07:30:53 | 768 | 12 | n/r | n/r | n/r | n/r | 756 | 495 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| backlog-auto-20261228-184133 | 04-finish | n/r | 2026-12-29 09:15:27 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| later-batch-9 | 01-01-gaps-denials-rounds | 2026-12-04 03:53:42 | 2026-12-04 03:56:50 | 188 | 0 | n/r | n/r | n/r | n/r | 188 | 85 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-batch-9 | 02-02-measure-safety-context | 2026-12-04 04:18:59 | 2026-12-04 04:22:09 | 190 | 0 | n/r | n/r | n/r | n/r | 190 | 158 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-batch-9 | 03-finish | n/r | 2026-12-04 05:37:32 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| later-clear | 01-plan-checks | 2026-12-11 02:10:41 | 2026-12-11 02:27:26 | 1005 | 6 | n/r | n/r | n/r | n/r | 999 | 346 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-clear | 02-driver-dev | 2026-12-11 03:24:43 | 2026-12-11 03:38:46 | 844 | 7 | n/r | n/r | n/r | n/r | 837 | 614 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-clear | 03-fixer-pr | 2026-12-11 07:00:18 | 2026-12-11 07:21:52 | 1293 | 9 | n/r | n/r | n/r | n/r | 1284 | 612 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-clear | 04-finish | n/r | 2026-12-11 12:31:20 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| later-clear-12 | 01-pins-e2e-accept | 2026-12-16 13:10:38 | 2026-12-16 13:14:01 | 203 | 14 | n/r | n/r | n/r | n/r | 189 | 110 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-clear-12 | 02-heavy-gate | 2026-12-16 13:39:07 | 2026-12-16 13:42:48 | 221 | 11 | n/r | n/r | n/r | n/r | 210 | 106 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-clear-12 | 03-finish | n/r | 2026-12-16 14:27:39 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| later-clear-29 | 01-inventory | 2026-12-22 14:29:46 | 2026-12-22 14:35:55 | 369 | 10 | n/r | n/r | n/r | n/r | 359 | 268 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-clear-29 | 02-event-cause | 2026-12-22 15:27:23 | 2026-12-22 15:37:40 | 618 | 13 | n/r | n/r | n/r | n/r | 605 | 396 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-clear-29 | 03-fix-origin | 2026-12-22 16:35:20 | 2026-12-22 16:41:26 | 366 | 17 | n/r | n/r | n/r | n/r | 349 | 236 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-clear-29 | 04-task-covers | 2026-12-22 17:41:09 | 2026-12-22 17:48:35 | 446 | 16 | n/r | n/r | n/r | n/r | 430 | 280 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-clear-29 | 05-event-links | 2026-12-22 18:30:53 | 2026-12-22 18:36:46 | 353 | 13 | n/r | n/r | n/r | n/r | 340 | 254 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-clear-29 | 06-report-marks | 2026-12-22 19:13:07 | 2026-12-22 19:30:41 | 1054 | 20 | n/r | n/r | n/r | n/r | 1034 | 330 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| later-clear-29 | 07-finish | n/r | 2026-12-23 01:10:09 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| mistral-provider | 01-research-trial | 2026-11-30 23:31:03 | 2026-11-30 23:37:27 | 385 | 0 | n/r | n/r | n/r | n/r | 385 | 64 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| mistral-provider | 02-provider-routing-and-roles | 2026-12-01 00:44:39 | 2026-12-01 00:54:18 | 579 | 0 | n/r | n/r | n/r | n/r | 579 | 278 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| mistral-provider | 03-finish | n/r | 2026-12-01 01:53:10 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| pipeline-addendum | 01-small-fixes | 2026-11-26 05:04:45 | 2026-11-26 05:12:33 | 468 | 0 | n/r | n/r | n/r | n/r | 468 | 231 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-addendum | 02-task-kinds | 2026-11-26 05:47:49 | 2026-11-26 05:58:46 | 657 | 0 | n/r | n/r | n/r | n/r | 657 | 292 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-addendum | 03-docs-gates | 2026-11-26 06:44:35 | 2026-11-26 09:41:51 | 10636 | 0 | n/r | n/r | n/r | n/r | 10636 | 218 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-addendum | 04-driver-limits | 2026-11-26 10:37:45 | 2026-11-26 10:50:51 | 786 | 0 | n/r | n/r | n/r | n/r | 786 | 306 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-addendum | 05-one-entry | 2026-11-26 11:34:12 | 2026-11-26 11:44:25 | 613 | 0 | n/r | n/r | n/r | n/r | 613 | 228 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-addendum | 06-ledger-runbooks | 2026-11-26 12:23:50 | 2026-11-26 12:27:08 | 198 | 0 | n/r | n/r | n/r | n/r | 198 | 170 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-addendum | 07-finish | n/r | 2026-11-26 14:59:35 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| pipeline-efficiency | 00-flaky-lsp-e2e | 2026-11-21 16:43:06 | 2026-11-21 16:44:01 | 55 | 0 | n/r | n/r | n/r | n/r | 55 | 54 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-efficiency | 01-gate-dedup | 2026-11-21 18:44:56 | 2026-11-21 18:46:49 | 113 | 0 | n/r | n/r | n/r | n/r | 113 | 112 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-efficiency | 02-agent-friction | 2026-11-21 19:47:17 | 2026-11-21 19:49:21 | 124 | 0 | n/r | n/r | n/r | n/r | 124 | 122 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-efficiency | 03-review-loop | 2026-11-21 22:17:49 | 2026-11-21 22:20:06 | 137 | 0 | n/r | n/r | n/r | n/r | 137 | 136 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-efficiency | 04-plan-checks | 2026-11-21 23:04:01 | 2026-11-21 23:07:07 | 186 | 0 | n/r | n/r | n/r | n/r | 186 | 185 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-efficiency | 05-report-path | 2026-11-22 00:32:21 | 2026-11-22 00:33:31 | 69 | 0 | n/r | n/r | n/r | n/r | 69 | 68 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-efficiency | 06-gate-hygiene | 2026-11-22 00:55:29 | 2026-11-22 00:57:05 | 96 | 0 | n/r | n/r | n/r | n/r | 96 | 95 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-efficiency | 07-plan-review | 2026-11-22 05:05:59 | 2026-11-22 05:08:15 | 136 | 0 | n/r | n/r | n/r | n/r | 136 | 135 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-efficiency | 08-index-generation | 2026-11-22 05:46:33 | 2026-11-22 05:48:08 | 95 | 0 | n/r | n/r | n/r | n/r | 95 | 94 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-efficiency | 09-env-preflight | 2026-11-22 06:20:14 | 2026-11-22 06:22:01 | 108 | 0 | n/r | n/r | n/r | n/r | 108 | 106 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-efficiency | 10-honest-numbers | 2026-11-22 07:00:22 | 2026-11-22 08:13:10 | 4367 | 0 | n/r | n/r | n/r | n/r | 4367 | 4341 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| pipeline-efficiency | 11-finish | n/r | 2026-11-22 08:35:40 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| planner-rules | 01-01-inventory | 2026-12-01 11:48:51 | 2026-12-01 11:51:38 | 166 | 0 | n/r | n/r | n/r | n/r | 166 | 48 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| planner-rules | 02-02-guidelines-and-checks | 2026-12-01 12:46:34 | 2026-12-01 12:53:50 | 436 | 0 | n/r | n/r | n/r | n/r | 436 | 139 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| planner-rules | 03-03-prepare-repo | 2026-12-01 14:11:20 | 2026-12-01 14:20:22 | 542 | 0 | n/r | n/r | n/r | n/r | 542 | 100 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| planner-rules | 04-04-run-lessons | 2026-12-01 16:08:20 | 2026-12-01 16:18:54 | 634 | 0 | n/r | n/r | n/r | n/r | 634 | 231 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| planner-rules | 05-05-doc-edits | 2026-12-01 21:21:38 | 2026-12-01 21:36:13 | 875 | 0 | n/r | n/r | n/r | n/r | 875 | 275 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| planner-rules | 06-finish | n/r | 2026-12-02 09:20:12 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| public-image | 01-public-text | 2026-12-10 06:51:58 | 2026-12-10 07:03:25 | 687 | 9 | n/r | n/r | n/r | n/r | 678 | 405 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| public-image | 02-container | 2026-12-10 09:00:09 | 2026-12-10 09:07:35 | 446 | 10 | n/r | n/r | n/r | n/r | 436 | 282 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| public-image | 03-pipeline-move | 2026-12-10 09:40:37 | 2026-12-10 09:59:24 | 1128 | 10 | n/r | n/r | n/r | n/r | 1118 | 974 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| public-image | 04-front-door | 2026-12-10 13:38:32 | 2026-12-10 15:44:03 | 7531 | 6819 | n/r | n/r | n/r | n/r | 712 | 553 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| public-image | 05-finish | n/r | 2026-12-10 21:22:44 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| public-ready | 01-private-content | 2026-11-25 16:54:49 | 2026-11-25 18:49:52 | 6903 | 0 | n/r | n/r | n/r | n/r | 6903 | 6728 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| public-ready | 02-packaging-safety | 2026-11-25 19:49:26 | 2026-11-25 19:55:37 | 371 | 0 | n/r | n/r | n/r | n/r | 371 | 132 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| public-ready | 03-bugs | 2026-11-25 21:01:31 | 2026-11-25 21:06:44 | 313 | 0 | n/r | n/r | n/r | n/r | 313 | 148 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| public-ready | 04-cost | 2026-11-25 21:38:40 | 2026-11-25 21:46:54 | 494 | 0 | n/r | n/r | n/r | n/r | 494 | 210 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| public-ready | 05-literals-errors | 2026-11-25 22:25:05 | 2026-11-25 23:41:47 | 4602 | 0 | n/r | n/r | n/r | n/r | 4602 | 210 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| public-ready | 06-splits-typing | 2026-11-26 00:18:46 | 2026-11-26 00:26:43 | 477 | 0 | n/r | n/r | n/r | n/r | 477 | 171 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| public-ready | 07-typing | 2026-11-26 01:01:19 | 2026-11-26 01:07:47 | 388 | 0 | n/r | n/r | n/r | n/r | 388 | 183 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| public-ready | 08-docs-tests | 2026-11-26 01:34:49 | 2026-11-26 01:37:49 | 180 | 0 | n/r | n/r | n/r | n/r | 180 | 112 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| public-ready | 09-finish | n/r | 2026-11-26 01:50:23 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| retro-m25 | 01-helpers-plan-checks | 2026-11-27 01:03:58 | 2026-11-27 01:10:07 | 369 | 0 | n/r | n/r | n/r | n/r | 369 | 140 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| retro-m25 | 02-wiring-tools-reports | 2026-11-27 11:32:11 | 2026-11-27 11:34:55 | 163 | 0 | n/r | n/r | n/r | n/r | 163 | 143 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| retro-m25 | 03-gate-timing-cost | 2026-11-27 12:14:57 | 2026-11-27 12:23:15 | 498 | 0 | n/r | n/r | n/r | n/r | 498 | 165 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| retro-m25 | 04-denials-routing | 2026-11-27 12:55:25 | 2026-11-27 13:00:57 | 333 | 0 | n/r | n/r | n/r | n/r | 333 | 145 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| retro-m25 | 05-code-quality | 2026-11-27 13:25:37 | 2026-11-27 15:51:13 | 8737 | 0 | n/r | n/r | n/r | n/r | 8737 | n/r | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| retro-m25 | 06-research-trial | 2026-11-27 16:40:59 | 2026-11-27 16:44:34 | 216 | 2 | n/r | n/r | n/r | n/r | 214 | 118 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| retro-m25 | 07-run-faults | 2026-11-27 16:58:27 | 2026-11-27 17:03:56 | 329 | 1 | n/r | n/r | n/r | n/r | 328 | 184 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| retro-m25 | 08-finish | n/r | 2026-11-27 21:44:14 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |
| test-pass | 01-isolation-known-fixes | 2026-12-07 14:26:11 | 2026-12-07 14:34:07 | 476 | 0 | n/r | n/r | n/r | n/r | 476 | 310 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| test-pass | 02-per-file-pass | 2026-12-07 16:01:15 | 2026-12-07 16:08:34 | 439 | 0 | n/r | n/r | n/r | n/r | 439 | 205 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| test-pass | 03-speed-ci-score | 2026-12-07 20:36:42 | 2026-12-07 20:43:24 | 402 | 0 | n/r | n/r | n/r | n/r | 402 | 186 | architect: no event in window; checks: no event in window; test run: no event in window; review: no event in window |
| test-pass | 04-finish | n/r | 2026-12-08 09:18:51 | n/r | n/r | n/r | n/r | n/r | n/r | n/r | n/r | no context event: start not recoverable |

Verdict: build (largest start to first dispatch 10636 s, pipeline-addendum 03-docs-gates; largest planning span 6728 s, public-ready 01-private-content)
