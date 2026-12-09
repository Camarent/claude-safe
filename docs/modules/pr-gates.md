---
paths: [.claude/tools/pipeline/pr_checkruns.py, .claude/tools/pipeline/pr_findings.py, .claude/tools/pipeline/pr_findings_brief.py, .claude/tools/pipeline/pr_findings_audit.py, .claude/tools/pipeline/pr_ops.py, .claude/tools/pipeline/pr_body.py, .claude/tools/pipeline/phases.py]
summary: pipeline merge gate: check runs read fail closed, PR alerts as new findings, the bounded fix round, the merge re-check of the exact head
---
# pr-gates

## Purpose
The pr-ready and merge steps of a stage PR decide from GitHub's own state, not from the local run alone.
Every check run of the PR head must be green, and every alert the PR adds must be fixed. A new alert starts a bounded fix round. A read that fails stops the step: it is never read as "no checks" or "no alerts".

## Public surface
- Check runs: `check_runs` (`.claude/tools/pipeline/pr_checkruns.py:35`) reads the check runs of a commit through the REST API (never `gh pr checks`). `CiReadError` (`.claude/tools/pipeline/pr_checkruns.py:9`) is raised when the read fails. `_pr_checks` (`.claude/tools/pipeline/pr_ops.py:248`) reads them for a PR head; `_checks_gate` (`.claude/tools/pipeline/pr_ops.py:492`) waits for them through `_checks_wait` (`.claude/tools/pipeline/pr_ops.py:482`), and a red result is BLOCKED. A name in the `checks_optional` setting does not block when it is red; the default `[]` means every check run blocks.
- Findings gate: `pr_findings.pr_alerts` (`pr_findings.py:209`) splits the alerts of a PR into `new` and `old`. Code-scanning alerts are compared with the base branch by rule, path and message. The code-scanning bot's PR review comments (`github-advanced-security`, with or without the `[bot]` suffix) also count as new, keyed by rule, path, line and message so the same text on another line is a new finding; a comment whose key is in `seen` (reported in an earlier round) is left out. Dependabot and secret-scanning alerts have no per-branch view, so they count as new when their file (the alert path, or a secret location path) is in the PR diff; an unknown diff or an alert with no path also counts as new. The read goes through `gh api`; the statuses in `ALERTS_OFF_STATUS` mean the API is off for the repo and are skipped, any other failure blocks with `FindingsReadError`.
- `_findings_gate` (`.claude/tools/pipeline/pr_ops.py:375`) reads the alerts of the PR. No new alert: the note lists the old ones. New alerts: a `FindingsFound` with the brief of the round, or `Blocked` when `final` is set. Non-final rounds pass the keys already reported (`seen_keys` in `pr_findings_brief.py`) and record the new ones (`remember_seen`), so a review comment reported in an earlier round and still open is left out until the final gate.
- Fix round: `pr_findings_brief` writes the brief of the new alerts into the stage's reports folder (one block per alert: rule, severity, path, enclosing symbol, message, rule help). `_ready_rounds` (`.claude/tools/pipeline/phases.py:159`) runs `pr-ready`, then on a FAIL one `fix-plan-pr-<n>` step with that brief, then `pr-ready-<n+1>`. It allows `findings_fix_rounds` fix rounds (default 2). The round after the last allowed one runs `pr-ready --final`, which is BLOCKED and has no brief.
- PR body: `build` (`.claude/tools/pipeline/pr_body.py:72`) generates the body from the stage folder (goal, task outcomes, gate and audit verdicts, cost, follow-ups; a missing record reads `not recorded`, no machine path is written). The draft PR is created with it (`gh pr create` at `.claude/tools/pipeline/pr_ops.py:157`), and each round refreshes it best-effort (`_refresh_body`, `.claude/tools/pipeline/pr_ops.py:336`).
- Merge re-check: `_head_recheck` (`.claude/tools/pipeline/pr_ops.py:500`) reads the head sha of the PR once. `_checks_gate` and `_findings_gate` (final) read the checks and alerts of that sha. `_merge_args` (`.claude/tools/pipeline/pr_ops.py:508`) builds `gh pr merge ... --match-head-commit <sha>`, so GitHub refuses the merge when the head moved after the re-check. There is no force path: a head that moved is checked again, not merged.
- Audit input: the `pr-alerts` step of the audit phase runs `pr_findings_audit`. It writes the open alerts of the stage's changed files (`git diff --name-only` of base...head) as a list for `audit-sec`. It is informational and never blocks; a read error writes a file that says so.
- Split modules: the CI, check-run and PR-alert gates before a merge are in [pr_checks.py](../../.claude/tools/pipeline/pr_checks.py), and the local merge, branch cleanup and dependabot sweep are in [pr_land.py](../../.claude/tools/pipeline/pr_land.py). `pr_ops` re-exports their names.
- Local gate: `scripts/dev.sh check` runs `ruff check .`, `ruff format --check .` and `mypy`. The `ruff` rules include the `S` (bandit-style security) set selected in `pyproject.toml`. The test folder has its own per-file ignores there.

## Invariants and gotchas
- Fail closed: a check-run or alert read that fails raises an error and blocks. It is never an empty list.
- The bounded round is counted in `pr-ready` steps, so a FAIL with a brief starts at most `findings_fix_rounds` fix rounds before `--final` blocks.
- `checks_optional` names check runs only. A red required check always blocks.
- The merge is pinned to one sha: the checks and alerts are read for that sha, and the merge names that sha with `--match-head-commit`.
- `pr-ready` pushes the branch first, then runs the local gates beside the CI wait (`pr_ready`). The PR is marked ready only after the local gates and the checks are green. A draft that had no checks gets a second CI wait after it is marked ready.
- Gate usage and the trailing-comment check on a `Test:` line run at plan time, before any PR exists. They are not PR gates; see [scripts.md](scripts.md) (Invariants, "Gate usage").

## Depends on / used by
- Depends on: the `gh` CLI and the GitHub REST and alerts APIs, [pr_base.py](../../.claude/tools/pipeline/pr_base.py), the `checks_optional` and `findings_fix_rounds` settings ([defaults.py](../../.claude/tools/pipeline/configuration/defaults.py)).
- Used by: the phases of a stage ([phases.py](../../.claude/tools/pipeline/phases.py)), the audit phases ([audit_phases.py](../../.claude/tools/pipeline/audit_phases.py)), and the settings described in [decisions.md](../decisions.md).
