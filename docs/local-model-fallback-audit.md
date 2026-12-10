# Local-model fallback audit

Every call site that uses the local model, and whether it falls back to one metered Haiku session when the local model is down. Files are under `agent-pipeline/tools`. `metered` means the call spends paid tokens; the local model itself is free.

Reference fallback: `pipeline/context_fallback.py` `context_fallback` (one headless Haiku session over the lp outlines and symbol definitions of the request, one `metrics.session_line` row).

| call site (file symbol) | falls back to Haiku | metered |
|---|---|---|
| pipeline/plan_run.py code_context | falls back to Haiku: yes | metered: yes |
| pipeline/context_fallback.py context_fallback | falls back to Haiku: yes | metered: yes |
| audit/audit_context.py _related | falls back to Haiku: yes | metered: yes |
| audit/audit_context.py _fallback_related | falls back to Haiku: yes | metered: yes |
| localmodel/plan_context.py phase_context | falls back to Haiku: yes | metered: yes |
| pipeline/phase_context.py phase_context | falls back to Haiku: yes | metered: yes |
| pipeline/steps_review.py _prereview_or_review | falls back to Haiku: yes | metered: yes |
| pipeline/steps_gate.py _gate_veto | falls back to Haiku: yes | metered: yes |
| localmodel/escalation_gate.py judge | falls back to Haiku: no | metered: no |
| search/local.py one_call | falls back to Haiku: yes | metered: yes |
| search/local.py cmd_review | falls back to Haiku: yes | metered: yes |
| pipeline/briefs_leads.py _search_leads | falls back to Haiku: yes | metered: yes |
| pipeline/stage_recall.py stage_context | falls back to Haiku: yes | metered: yes |
| pipeline/audit_phases.py reaudit_context_steps | falls back to Haiku: yes | metered: yes |

## Gaps

The one `no` row is the escalate-ladder veto, an allowed exception:

- localmodel/escalation_gate.py judge: allowed exception. The escalate-ladder veto stays local-only: a Haiku veto would decide the ladder alone.
