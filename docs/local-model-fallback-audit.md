# Local-model fallback audit

Every call site that uses the local model, and whether it falls back to one metered Haiku session when the local model is down. Files are under `.claude/tools`. `metered` means the call spends paid tokens; the local model itself is free.

Reference fallback: `pipeline/context_fallback.py` `context_fallback` (one headless Haiku session over the lp outlines and symbol definitions of the request, one `metrics.session_line` row).

| call site (file symbol) | falls back to Haiku | metered |
|---|---|---|
| pipeline/plan_run.py code_context | falls back to Haiku: yes | metered: yes |
| pipeline/context_fallback.py context_fallback | falls back to Haiku: yes | metered: yes |
| audit/audit_context.py _related | falls back to Haiku: yes | metered: yes |
| audit/audit_context.py _fallback_related | falls back to Haiku: yes | metered: yes |
| localmodel/plan_context.py phase_context | falls back to Haiku: no | metered: no |
| pipeline/phase_context.py phase_context | falls back to Haiku: no | metered: no |
| pipeline/steps_review.py _prereview_or_review | falls back to Haiku: no | metered: no |
| pipeline/steps_gate.py _gate_veto | falls back to Haiku: no | metered: no |
| localmodel/escalation_gate.py judge | falls back to Haiku: no | metered: no |
| search/local.py one_call | falls back to Haiku: no | metered: no |
| search/local.py cmd_review | falls back to Haiku: no | metered: no |
| pipeline/briefs_leads.py _search_leads | falls back to Haiku: no | metered: no |
| pipeline/stage_recall.py stage_context | falls back to Haiku: no | metered: no |
| pipeline/audit_phases.py reaudit_context_steps | falls back to Haiku: no | metered: no |

## Gaps

Each `no` row needs a Haiku fallback, except the one escalate-ladder veto:

- pipeline/phase_context.py phase_context: fix, per-phase context falls back to one metered Haiku session (task-3).
- localmodel/plan_context.py phase_context: fix, same fallback as the row above (task-3).
- pipeline/steps_review.py _prereview_or_review: fix, the local pre-review needs a Haiku fallback.
- pipeline/steps_gate.py _gate_veto: fix, the local judge gate needs a Haiku fallback.
- search/local.py one_call: fix, the local judge and review calls need a Haiku fallback.
- search/local.py cmd_review: fix, the local review command needs a Haiku fallback.
- pipeline/briefs_leads.py _search_leads: fix, the lead search needs a Haiku fallback.
- pipeline/stage_recall.py stage_context: fix, the recall context needs a Haiku fallback.
- pipeline/audit_phases.py reaudit_context_steps: fix, the re-audit context needs a Haiku fallback.
- localmodel/escalation_gate.py judge: allowed exception. The escalate-ladder veto stays local-only: a Haiku veto would decide the ladder alone.
