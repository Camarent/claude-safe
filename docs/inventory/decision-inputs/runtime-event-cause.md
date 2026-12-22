# Runtime event cause: why and reason prefix matches

Decisions that read the `why` of a dispatch event or the `reason` of a report event, by prefix, equality, containment or regex.

| path:line | symbol | kind | decides | field | phase | status |
|---|---|---|---|---|---|---|
| agent-pipeline/tools/pipeline/e1.py:48 | _script_ids | string | script dispatch ids of a word (why startswith word) | dispatch why | 02-event-cause | converted |
| agent-pipeline/tools/pipeline/e1.py:91 | missing_harness_escalate | regex | escalate when a report reason names a missing harness phrase | report reason | 02-event-cause | open |
| agent-pipeline/tools/pipeline/e1.py:109 | _sonnet_e1_dispatched | string | a Sonnet dev dispatch already made for an E1 route (why startswith E1() | dispatch why | 02-event-cause | converted |
| agent-pipeline/tools/pipeline/event_cause.py:165 | script_ids | string | script dispatch ids of a cause (the cause field, else the old why word) | dispatch why | 02-event-cause | converted |
| agent-pipeline/tools/pipeline/steps_history.py:142 | _extra_rounds_ran | string | count of dispatches the event log marks as extra review rounds (the extra_round field, else the old why marker) | dispatch why | 02-event-cause | converted |
| agent-pipeline/tools/pipeline/steps_env.py:10 | _repair_events | string | environment repair dispatches of a task (why startswith repair marker) | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_env.py:32 | env_repair_kind | string | test or gates kind of a repair (why endswith kind marker) | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_gate.py:82 | _gate_after_failure | string | escalation gate dispatch after a failure (why startswith escalation gate) | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_review.py:95 | _after_reviewer | string | a FAIL with the check-error reason is not a review failure | report reason | 02-event-cause | converted |
| agent-pipeline/tools/pipeline/briefs.py:358 | _test_run_ids | string | script dispatch ids of test runs (why startswith test run) | dispatch why | 02-event-cause | converted |
| agent-pipeline/tools/pipeline/routing_log.py:26 | _logged | regex | route counted as logged when why matches the E1 letter regex or the route prefix | dispatch why | 02-event-cause | converted |
| agent-pipeline/tools/pipeline/routing_log.py:50 | off_rule | string | E1(a) and E1(b) routes short of their try limits (why startswith E1(a) or E1(b)) | dispatch why | 02-event-cause | converted |
| agent-pipeline/tools/pipeline/verdicts.py:91 | is_unclear | string | unclear verdict when the reason is in the unclear set or contains the killed return code | report reason | 02-event-cause | open |
| agent-pipeline/tools/pipeline/verdicts.py:98 | missing_note | string | note text chosen by equality of the reason with the no-report, stub and check-error reasons | report reason | 02-event-cause | open |
| agent-pipeline/tools/pipeline/cli_orch_verdicts.py:81 | _blocks_auto_retry | string | a prior check-error reason blocks an automatic retry | report reason | 02-event-cause | open |
| agent-pipeline/tools/pipeline/cli_orch_verdicts.py:86 | _auto_retry | string | automatic retry when the reason is unclear and is no-report | report reason | 02-event-cause | open |
| agent-pipeline/tools/pipeline/cli_orch.py:217 | _log_ask | string | a repeated ask with the same message as the last event is not logged | ask message | 02-event-cause | open |
| agent-pipeline/tools/pipeline/triggers.py:119 | _stuck_signals | string | ask messages whose task prefix is not an audit-fix task count as stuck | ask message | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_dispatch.py:145 | _is_lead_retry | string | a retry is the lead's when not auto and from is not script or review | retry from | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_verify.py:26 | blocked_for_checks | regex | a BLOCKED is about tests or the environment, not an owner decision | report reason and why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps.py:326 | _script_followup | string | next step after a script report: checks after a BLOCKED, environment repair, docfix (script_ids by why) | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps.py:426 | _taskgate_fails | string | task gate failures of a task, counted by the task gates why prefix | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_gate.py:61 | _after_task_gates_red | string | judge reads dev, reviewer and test failures when the last event is a task-gates report | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_review.py:156 | _docfix_dispatch | string | docfix dispatch made or skipped by its why in the task log | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_review.py:236 | _job_check_followup | string | next step after a job check: the last event is a job check dispatch | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_review.py:245 | _job_check_script | string | job check dispatch made when the check has not run since the last dev DONE | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_review.py:265 | _scope_script | string | scope check dispatch made when the check has not run since the last dev DONE | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_review.py:275 | _after_gate | string | next step after a gate: the scope check ran when the last event carries its why | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_review.py:283 | _preflight_script | string | preflight dispatch skipped when _script_fails count reaches PREREVIEW_FREE_ROUNDS | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_review.py:299 | _script_fails | string | FAIL count of a script's dispatches by why prefix; a pre-review or preflight is skipped after PREREVIEW_FREE_ROUNDS | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_review.py:322 | _prereview_done | string | another pre-review skipped when _script_fails count reaches PREREVIEW_FREE_ROUNDS | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_research.py:45 | _research_after_apply | string | test run dispatch made after a research apply when none ran (script_ids by why) | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_research.py:53 | _next_research | string | research apply dispatch made or skipped by the last script event's why | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/steps_phase.py:56 | _next_webtest | string | test run dispatch made when no test run is in the task log (script_ids by why) | dispatch why | 02-event-cause | open |
| agent-pipeline/tools/pipeline/cleanup.py:137 | cleanup | string | worktree removal forced when the verdict reason is gone | none: worktree state from _verdict, not event or report text | - | keep |
| agent-pipeline/tools/retro/retro_gate_lines.py:15 | _script_ids | string | retro counter of script dispatches by why prefix | none: retro report only, changes no route, verdict, dispatch, retry, gate or merge | - | keep |
| agent-pipeline/tools/pipeline/steps.py:251 | _evidence_green | string | unclear BLOCKED with a commit and green Test lines counts as evidence, no synthetic DONE | report reason | 02-event-cause | converted |
| agent-pipeline/tools/pipeline/vibe_log.py:83 | _refused_before | string | whether the same vibe refusal was already logged, by equal why | none: vibe blocked-log why, not a dispatch why or report reason | - | keep |
| agent-pipeline/tools/pipeline/vibe_log.py:102 | _same_rule_rows | string | refusals grouped by rule of their why, which stops the run at VIBE_SAME_REFUSAL_STOP | none: vibe blocked-log why, not a dispatch why or report reason | - | keep |

Scanned: agent-pipeline/tools/pipeline/e1.py, agent-pipeline/tools/pipeline/steps.py, agent-pipeline/tools/pipeline/steps_history.py, agent-pipeline/tools/pipeline/steps_env.py, agent-pipeline/tools/pipeline/steps_gate.py, agent-pipeline/tools/pipeline/steps_review.py, agent-pipeline/tools/pipeline/steps_research.py, agent-pipeline/tools/pipeline/steps_phase.py, agent-pipeline/tools/pipeline/steps_docfix.py, agent-pipeline/tools/pipeline/steps_dispatch.py, agent-pipeline/tools/pipeline/steps_verify.py, agent-pipeline/tools/pipeline/briefs.py, agent-pipeline/tools/pipeline/routing_log.py, agent-pipeline/tools/pipeline/verdicts.py, agent-pipeline/tools/pipeline/cli_orch_verdicts.py, agent-pipeline/tools/pipeline/cli_orch.py, agent-pipeline/tools/pipeline/triggers.py, agent-pipeline/tools/pipeline/cleanup.py, agent-pipeline/tools/retro/retro_gate_lines.py, agent-pipeline/tools/tests/test_decision_inventory.py, agent-pipeline/tools/pipeline/vibe_log.py
