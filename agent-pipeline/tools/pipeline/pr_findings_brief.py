"""The brief of the new pr-ready findings for the fix-plan step: one markdown file under the stage's reports dir, one block per alert with its rule, severity, path, enclosing symbol, message and rule help. The architect reads it as real findings of the PR that tasks must fix."""

import ast
import os

from .configuration import WORK_DIR
from .pr_findings import Alert
from .util import work_path, write_text

BRIEF_HEADER = "These are real new findings of this PR, not notes to argue with: every one must be fixed by a task of the plan."
CI_SECTION_HEADER = "## Failing CI"
CI_SECTION_NOTE = "The checks of this PR are red as well: the failures below must be fixed by tasks of the plan too."
REPORTS_SUBDIR = "reports"
UNKNOWN_SYMBOL = "unknown"


def _enclosing_symbol(root: str, path: str, line: int | None) -> str:
    """-> the innermost def/class of a .py file that holds `line`, UNKNOWN_SYMBOL when the file or the line is not known. A relative `path` is repo-relative: it is resolved against `root`."""
    if line is None or not path.endswith(".py"):
        return UNKNOWN_SYMBOL
    try:
        with open(os.path.join(root, path), encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=path)
    except (OSError, SyntaxError, ValueError):
        return UNKNOWN_SYMBOL
    best: tuple[int, str] | None = None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            end = node.end_lineno or node.lineno
            if node.lineno <= line <= end and (best is None or node.lineno > best[0]):
                best = (node.lineno, node.name)
    return best[1] if best else UNKNOWN_SYMBOL


def _block(root: str, alert: Alert) -> str:
    """-> the markdown block of one alert, its path repo-relative to `root`."""
    where = f"{alert.path}:{alert.line}" if alert.line is not None else alert.path
    return "\n".join(
        [
            f"## {alert.rule} ({alert.severity})",
            f"- path: {where}",
            f"- symbol: {_enclosing_symbol(root, alert.path, alert.line)}",
            f"- message: {alert.message}",
            f"- rule help: {alert.help}",
            "",
        ]
    )


def write_brief(a_dir: str, stage: str, alerts: list[Alert], rnd: int, ci_red: str = "") -> str:
    """Write the findings brief of round `rnd` to `<a_dir>/.work/<stage>/reports/pr-findings-<rnd>.md` and -> its path. A non-empty `ci_red` (the CiRedError text of red checks) adds a 'Failing CI' section before the alert blocks; "" writes no such section."""
    ci_part = [CI_SECTION_HEADER, CI_SECTION_NOTE, ci_red, ""] if ci_red else []
    text = "\n".join([f"# PR findings of stage {stage}, round {rnd}", "", BRIEF_HEADER, ""] + ci_part + [_block(a_dir, a) for a in alerts])
    # work_path places a name by its prefix; this name has none, so pass the reports subdir as the stage dir (as save_audit_reply does for its audits)
    stage_dir = os.path.join(a_dir, WORK_DIR, stage)
    path = work_path(os.path.join(stage_dir, REPORTS_SUBDIR), f"pr-findings-{rnd}.md", create=True)
    write_text(path, text)
    return path
