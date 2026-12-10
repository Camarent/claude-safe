# Readers per internal file group

Input for the keep or clear decisions of the public-text stage. Readers found by `git grep` over tracked files, excluding the group's own files, except doc links between files of the same group (listed, marked "intra-group"). Rule for the verdict: keep when a tracked code file reads the file (open, constant, fixture read); clear when only docs or comments name it. Mixed: the group has files of both kinds, and the keep list names the files to keep.

Validators that read inventory files:
- `agent-pipeline/tools/tests/validate_inventory.py` `validate_path`: reads `docs/inventory/planner-rules-inventory.md` (fixed path, `REPORT_REL`) and every `.md` under `agent-pipeline/agents`, `agent-pipeline/practices`, `agent-pipeline/skills`, `agent-pipeline/commands` (`walk_md`).
- `agent-pipeline/tools/ui_inventory_check.py` `load`: reads only the INVENTORY.json path given as argument; no fixed inventory file.

## Group: inventory test-pass logs (docs/inventory/test-pass/)

Files: `batches.md`, `batch-01.md` to `batch-17.md`.
Readers:
- `agent-pipeline/tools/tests/test_per_file_pass.py` `check_fragment` (reads the `MANIFEST` constant `batches.md` and every fragment in `FRAGMENT_DIR`)
- `docs/decisions.md` (test-pass section; doc link)
- `docs/modules/tests.md` (doc link)
verdict: keep

## Group: other inventory files (docs/inventory/, not test-pass)

Files: `part-agents.md`, `part-findings.md`, `part-practices.md`, `part-prepare.md`, `part-rest.md`, `planner-rules-inventory.md`, `stability-after-phase-3.md`, `test-baseline.md`, `test-baseline-after-phase-2.md`, `test-score.md`, `xdist-trial.md`.

Per file:
- `planner-rules-inventory.md`: `agent-pipeline/tools/tests/validate_inventory.py` `validate_path` (fixed read); `agent-pipeline/tools/tests/test_load_map.py` (comment only, not a read). Also named by `docs/inventory/part-findings.md` (intra-group doc link, "Other" list).
- `part-agents.md`: readers: none
- `part-findings.md`: readers: none
- `part-practices.md`: readers: none
- `part-prepare.md`: readers: none
- `part-rest.md`: readers: none
- `stability-after-phase-3.md`: `docs/decisions.md` (doc link, test-pass section)
- `test-baseline.md`: `docs/modules/tests.md` (doc link); `docs/inventory/test-baseline-after-phase-2.md` (intra-group doc link)
- `test-baseline-after-phase-2.md`: `docs/decisions.md` (doc link); `docs/inventory/stability-after-phase-3.md` (intra-group doc link); `docs/inventory/test-score.md` (intra-group doc link); `docs/inventory/xdist-trial.md` (intra-group doc link)
- `test-score.md`: `docs/decisions.md` (doc link)
- `xdist-trial.md`: `docs/decisions.md` (doc link)

verdict: mixed
keep: `docs/inventory/planner-rules-inventory.md`

## Group: trials (docs/trials/)

Files: `bakeoff-result.md`, `mistral-research.md`, `mistral-routing.md`, `mistral-trial.md`, `usage-audit.md`.

Per file:
- `mistral-research.md`: `agent-pipeline/tools/localmodel/vibe_bakeoff.py` `DEFAULT_DOC` (fixed read: the candidate models for the bake-off); `agent-pipeline/tools/tests/test_vibe_bakeoff.py` (reads DEFAULT_DOC via read_text); `docs/trials/mistral-trial.md` (intra-group doc link)
- `mistral-routing.md`: `agent-pipeline/tools/tests/test_providers_router.py` `TRIAL_DOC` (read: routes seeded from it); `agent-pipeline/tools/pipeline/configuration/literals.py` (comment, seeds the routes); `agent-pipeline/practices/providers.md` (doc link, rule to add rows here); `docs/trials/mistral-trial.md` (intra-group doc link)
- `mistral-trial.md`: `agent-pipeline/practices/providers.md` (doc link: where the trial report is written)
- `bakeoff-result.md`: `docs/trials/mistral-trial.md` (intra-group doc link)
- `usage-audit.md`: `docs/trials/mistral-trial.md` (intra-group doc link)

verdict: mixed
keep: `docs/trials/mistral-research.md`, `docs/trials/mistral-routing.md`

## Group: research (docs/research/)

Files: `auto-fixer-hooks.md`, `mistral-refusals.md`, `retry-hardening-cut-cause.md`, `retry-hardening-vibe-refusals.md`.

Per file:
- `auto-fixer-hooks.md`: readers: none
- `mistral-refusals.md`: readers: none
- `retry-hardening-cut-cause.md`: readers: none
- `retry-hardening-vibe-refusals.md`: `agent-pipeline/tools/tests/test_vibe_confine_dev_calls.py` module docstring (cite only, the test does not read the file)

verdict: clear

## Group: audit-overrides file (AUDIT.md)

Readers, code (the tools read the thresholds, tools and exclusions; test files use it as fixture text):
- `agent-pipeline/tools/audit/audit_run.py`, `agent-pipeline/tools/audit/dev_tools.py`, `agent-pipeline/tools/audit/qualityrun.py`
- `agent-pipeline/tools/pipeline/audit_phases.py`, `audit_web_phases.py`, `briefs.py`, `briefs_notes.py`, `cli_orch.py`, `configuration/defaults.py`, `configuration/limits.py`, `extra_tools.py`, `plan_lint.py`, `plan_rules_gates.py`, `prepare_checks.py`, `prepare_repo.py`, `report_preflight.py`, `starter_tools.py`
- `agent-pipeline/tools/search/leads_docs.py`
- `agent-pipeline/tools/ux_run.py`
- Tests and fixtures: `agent-pipeline/tools/tests/integration/test_real_project.py`, `orch_harness.py`, `support/project.py`, `test_audit_escalate.py`, `test_audit_freshness.py`, `test_audit_run.py`, `test_audit_run_main.py`, `test_audit_sec_alerts.py`, `test_audit_ui_e2e.py`, `test_briefs_rules.py`, `test_dev_tools.py`, `test_driver_script.py`, `test_extra_tools_cli.py`, `test_leads_for_runs.py`, `test_limits.py`, `test_orch_phases_a.py`, `test_plan_lint.py`, `test_plan_rules.py`, `test_plan_wiring_step.py`, `test_prepare_repo.py`, `test_report_only_fix_round.py`, `test_starter_tools.py`, `test_tool_probe_needed.py`, `test_ux_run.py`, `test_wave.py`
- Markdown contracts (name it as a file to read): `agent-pipeline/ORCHESTRATOR.md`, `agent-pipeline/agents/arch-auditor.md`, `agent-pipeline/agents/architect.md`, `agent-pipeline/agents/dev/rare-rules.md`, `agent-pipeline/agents/sec-auditor.md`, `agent-pipeline/practices/audits.md`, `agent-pipeline/practices/bash.md`, `agent-pipeline/practices/cpp.md`, `agent-pipeline/practices/guidelines/base.md`, `agent-pipeline/practices/js.md`, `agent-pipeline/practices/orch-pipeline.md`, `agent-pipeline/practices/pipeline-dev.md`, `agent-pipeline/practices/pipeline-graph.md`, `agent-pipeline/practices/pipeline-steps.md`, `agent-pipeline/practices/plan-base-integrity.md`, `agent-pipeline/skills/prepare-repo/SKILL.md`, `docs/inventory/part-findings.md`, `docs/inventory/part-prepare.md`, `docs/inventory/planner-rules-inventory.md`

verdict: keep

## Group: headless session logs (docs/headless-session-logs.md)

Readers:
- `agent-pipeline/tools/tests/test_ledger.py` (comment cites the file; no read)
- `docs/inventory/part-findings.md` (doc link, "Other" list)
- `docs/inventory/planner-rules-inventory.md` (doc link, "Other" list)
- `agent-pipeline/practices/orch-pipeline.md` (doc link, cost-layout rule)

verdict: clear
