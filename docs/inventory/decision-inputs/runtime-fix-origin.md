# Runtime decisions: fix-plan origin and step type

Decisions that tell a fix-plan round, or an audit step, apart from other steps by dispatch order or by a step-id string.

| path:line | symbol | kind | decides | field | phase | status |
|---|---|---|---|---|---|---|
| agent-pipeline/tools/pipeline/triggers.py:57 | fix_task_ids | order | which dev tasks count as fix tasks (dispatched after the first fix-plan report) | Origin: fix-plan header of the task file; event order only for a log without a known key | 03-fix-origin | converted |
| agent-pipeline/tools/pipeline/cli_orch.py:141 | _record_dispatch | string | whether a fix-plan architect dispatch records the stage plan digest | kind field of the dispatch, else step id prefix FIX_PLAN; role architect | 03-fix-origin | converted |
| agent-pipeline/tools/pipeline/cli_orch.py:268 | _materialize_audit | string | whether an audit step with no report file gets its report copied to audits | kind field of the dispatch, else step id prefix audit-; role auditor, verdict CLEAN or FIXES | 03-fix-origin | converted |
| agent-pipeline/tools/pipeline/cli_orch.py:316 | plan_check_after_report | string | whether a fix-plan DONE report gets a retry note with the start-check problems | kind field of the dispatch, else step id prefix FIX_PLAN; role architect, verdict DONE | 03-fix-origin | converted |
| agent-pipeline/tools/pipeline/plan_start_gate.py:40 | plan_check_ask | string | whether a fix-plan step asks the lead after its last DONE report still fails the start checks | last event per task id with kind fix-plan (else step id prefix FIX_PLAN), verdict DONE | 03-fix-origin | converted |
| agent-pipeline/tools/pipeline/graph.py:67 | _limit_problem | string | whether the max_tasks limit applies (no limit once any fix-plan report exists) | event log: any report whose kind is fix-plan (else step id prefix fix-plan) | 03-fix-origin | converted |
| agent-pipeline/tools/pipeline/graph.py:277 | _done_message | string | whether the audits word is in the stage-end message | event log: report whose kind is audit (else step id prefix audit-) | 03-fix-origin | converted |
| agent-pipeline/tools/pipeline/providers.py:45 | route_of | string | route of an architect step: the fix-plan route when the step is a fix-plan round | kind field of the dispatch, else step id prefix FIX_PLAN; agent architect | 03-fix-origin | converted |
| agent-pipeline/tools/pipeline/audit_phases.py:116 | audit_report_name | string | report file name of an audit step, None for a step that is no audit | kind of the step via kind_of_task, KIND_AUDIT; the report name is the step id minus the escalate suffix plus .md | 03-fix-origin | converted |
| agent-pipeline/tools/pipeline/audit_phases.py:310 | stale_rerun | order | whether the fix-plan round runs or waits for the stale audits to re-run first | none: exact step id lookup of fix-plan-N, latest event of a step | - | keep |
| agent-pipeline/tools/pipeline/phases.py:308 | _ready_rounds | order | whether a fix-plan-pr-N step follows a pr-ready FAIL, or the graph ends | none: exact step id lookup of pr-ready, latest verdict of a step | - | keep |

Scanned: agent-pipeline/tools/pipeline/triggers.py, agent-pipeline/tools/pipeline/cli_orch.py, agent-pipeline/tools/pipeline/graph.py, agent-pipeline/tools/pipeline/providers.py, agent-pipeline/tools/pipeline/audit_phases.py, agent-pipeline/tools/pipeline/phases.py, agent-pipeline/tools/pipeline/gate_paths.py, agent-pipeline/tools/pipeline/phases_test.py, agent-pipeline/tools/pipeline/configuration/verdicts.py, agent-pipeline/tools/pipeline/configuration/flags.py
