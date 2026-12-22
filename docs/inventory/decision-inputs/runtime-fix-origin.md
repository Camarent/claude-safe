# Runtime decisions: fix-plan origin and step type

Decisions that tell a fix-plan round, or an audit step, apart from other steps by dispatch order or by a step-id string.

| path:line | symbol | kind | decides | field | phase | status |
|---|---|---|---|---|---|---|
| agent-pipeline/tools/pipeline/triggers.py:57 | fix_task_ids | order | which dev tasks count as fix tasks (dispatched after the first fix-plan report) | event log: first report whose task starts with fix-plan, then dev dispatch events after it | 03-fix-origin | open |
| agent-pipeline/tools/pipeline/cli_orch.py:141 | _record_dispatch | string | whether a fix-plan architect dispatch records the stage plan digest | dispatch task id starts with FIX_PLAN, role architect | 03-fix-origin | open |
| agent-pipeline/tools/pipeline/cli_orch.py:268 | _materialize_audit | string | whether an audit step with no report file gets its report copied to audits | dispatch task id starts with audit-, role auditor, verdict CLEAN or FIXES | 03-fix-origin | open |
| agent-pipeline/tools/pipeline/cli_orch.py:316 | plan_check_after_report | string | whether a fix-plan DONE report gets a retry note with the start-check problems | dispatch task id starts with FIX_PLAN, role architect, verdict DONE | 03-fix-origin | open |
| agent-pipeline/tools/pipeline/plan_start_gate.py:40 | plan_check_ask | string | whether a fix-plan step asks the lead after its last DONE report still fails the start checks | last event per task id starts with FIX_PLAN, verdict DONE | 03-fix-origin | open |
| agent-pipeline/tools/pipeline/graph.py:67 | _limit_problem | string | whether the max_tasks limit applies (no limit once any fix-plan report exists) | event log: any report whose task starts with fix-plan | 03-fix-origin | open |
| agent-pipeline/tools/pipeline/graph.py:277 | _done_message | string | whether the audits word is in the stage-end message | event log: report whose task starts with audit- | 03-fix-origin | open |
| agent-pipeline/tools/pipeline/providers.py:45 | route_of | string | route of an architect step: the fix-plan route when the step id starts with FIX_PLAN | step id of the dispatch starts with FIX_PLAN, agent architect | 03-fix-origin | open |
| agent-pipeline/tools/pipeline/audit_phases.py:116 | audit_report_name | string | report file name of an audit step, None for a step that is no audit | step id starts with audit- | 03-fix-origin | open |
| agent-pipeline/tools/pipeline/audit_phases.py:307 | stale_rerun | order | whether the fix-plan round runs or waits for the stale audits to re-run first | event log: any report event of the step id fix-plan-N | 03-fix-origin | open |
| agent-pipeline/tools/pipeline/phases.py:308 | _ready_rounds | order | whether a fix-plan-pr-N step follows a pr-ready FAIL, or the graph ends | last verdict of the pr-ready step id, round number N | 03-fix-origin | open |

Scanned: agent-pipeline/tools/pipeline/triggers.py, agent-pipeline/tools/pipeline/cli_orch.py, agent-pipeline/tools/pipeline/graph.py, agent-pipeline/tools/pipeline/providers.py, agent-pipeline/tools/pipeline/audit_phases.py, agent-pipeline/tools/pipeline/phases.py, agent-pipeline/tools/pipeline/gate_paths.py, agent-pipeline/tools/pipeline/phases_test.py, agent-pipeline/tools/pipeline/configuration/verdicts.py, agent-pipeline/tools/pipeline/configuration/flags.py
