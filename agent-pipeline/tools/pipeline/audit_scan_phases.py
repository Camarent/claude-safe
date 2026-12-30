"""Script steps before the audits that no AUDIT.md tool block names: the project scans and the open alerts of the PR."""

import shlex

from . import pr_mode
from .configuration import DONE, tool_cmd
from .steps_phase import step


def scans_phase(a, cfg):
    if cfg.get("scans"):  # deterministic scans (gitleaks, cargo audit ...) by script: the auditors read the file
        yield [
            step(
                "scans",
                "script",
                None,
                f"{tool_cmd('audit/scans.py')} --dir {shlex.quote(a.dir)} --stage {a.stage}",
                {DONE},
                None,
                "before the audits: pipeline.json `scans` commands by script, output in scans.md",
            )
        ]


def pr_alerts_phase(a):
    """Best-effort script step before the audits: the open alerts of the stage's changed files, by script;
    only when the stage has a PR (informational, never blocks)."""
    if pr_mode.pr_active(a):
        yield [
            step(
                "pr-alerts",
                "script",
                None,
                f"{tool_cmd('pipeline/pr_findings_audit.py')} --dir {shlex.quote(a.dir)} --stage {a.stage} "
                f"--name {shlex.quote(getattr(a, 'feature', None) or a.stage)} --out .work/{a.stage}/audits/pr-alerts.md",
                {DONE},
                None,
                "before audit-sec: open alerts of the changed files, by script (best effort, never blocks)",
            )
        ]
