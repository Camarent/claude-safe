# Usage audit: Sonnet/Opus per pipeline role

**Scope:** metrics in `.work/retro-m25*/**/metrics.jsonl` (retro-m25, -followup, -followup2 and their phases). 1650 unique session rows, $21.64 total. Tokens = input + output + cache_read + cache_write. Script steps cost $0. Task file has no Goal/Steps headings; used its Done list as steps.

| Place (Sonnet/Opus selected) | Role / model | Sessions | Tokens | Cost USD | Cost share | Source | Recommendation |
|---|---|---|---|---|---|---|---|
| Architect first plan (default Sonnet) | architect / sonnet | 26 | 13,173,728 | 5.703 | 26.3% | `plan_run.py:291`, `plan_run.py:82-84` | Stay on Claude: plans drive all later work |
| Architect Opus rerun after Sonnet ESCALATE | architect / opus | 0 in retro family; 4 across all `.work` ($6.23) | n/a | n/a | 0% here | `plan_run.py:266-268` | Fallback only |
| E1 ladder dev (Sonnet) and owner_sonnet dev | dev / sonnet | 50 | 10,100,055 | 5.619 | 26.0% | `e1.py:125`, `e1.py:83`, `steps.py:620` | Fallback only: Haiku first, Sonnet on E1 escalation |
| E1 reviewer (Sonnet) | reviewer / sonnet | 5 | 1,114,669 | 0.781 | 3.6% | `e1.py:59`, `steps_history.py:97` | Fallback only |
| Arch auditor (Sonnet first pass) | arch-auditor / sonnet | 5 | 1,414,597 | 0.984 | 4.5% | `audit_phases.py:196-203` | Stay on Claude |
| Sec auditor (Sonnet first pass) | sec-auditor / sonnet | 5 | 772,830 | 0.646 | 3.0% | `audit_phases.py:196-203` | Stay on Claude |
| Auditor Opus rerun (effort high / ESCALATE) | arch/sec-auditor / opus | 0 | n/a | n/a | 0% | `audit_phases.py:200`, `audit_phases.py:386` | Fallback only |
| Merger fix (Sonnet, explicit) | merger / sonnet | 0 in retro family; 6 across all `.work` ($1.03) | n/a | n/a | 0% here | `graph_merge_fix.py:222`, `graph_merge_steps.py:87` | Fallback only |

Sonnet rows total $13.733 = 63.5% of $21.64.

**Not Sonnet/Opus (named in task, defaults to Haiku):**
- plan-reviewer: `agents/plan-reviewer.md:5` haiku; `plan_run.py:238`.
- final-docs: `phases.py:630-632` (docs-writer, MODEL_HAIKU).
- fix-plan: dispatched as dev (`audit_phases.py:333`, `phases.py:173`); per-step model not verified.

**Haiku reference:** dev/haiku 289 sessions, $4.94 (22.8%); reviewer/haiku 174, $2.64 (12.2%).

**Could not find:** Opus auditor rows in metrics; architect fix-round dispatch (only `plan_run.py` and `cli_feature.py` found). No row can be split E1 vs owner_sonnet: `why` field is not in metrics rows. No Mistral quality data in tree, so no row gets "move to Mistral".

**Test line:** `cs-qrun -- bash -c 'grep -qi "final-docs" docs/trials/usage-audit.md'` fails in the repo root (exit 2: file absent there). It passes against `.wt/mistral-provider/phases/01-research-trial/task-2/claude-safe/docs/trials/usage-audit.md` (exit 0). Log: `.work/mistral-provider/phases/01-research-trial/tmp/qrun-1831700-1796083045181679064.log`.
