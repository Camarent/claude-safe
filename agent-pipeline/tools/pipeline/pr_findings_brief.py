"""The brief of the new pr-ready findings for the fix-plan step: one markdown file under the stage's reports dir, one block per alert with its rule, severity, path, enclosing symbol, message and rule help. The architect reads it as real findings of the PR that tasks must fix."""

import ast
import json
import os

from .configuration import WORK_DIR
from .pr_findings import Alert, _review_key
from .util import work_path, write_text

BRIEF_HEADER = "These are real new findings of this PR, not notes to argue with: every one must be fixed by a task of the plan."
REPORTS_SUBDIR = "reports"
UNKNOWN_SYMBOL = "unknown"
SEEN_FILE = "pr-findings-seen.json"  # keys of the review-comment findings reported in earlier rounds of a stage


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


def write_brief(a_dir: str, stage: str, alerts: list[Alert], rnd: int) -> str:
    """Write the findings brief of round `rnd` to `<a_dir>/.work/<stage>/reports/pr-findings-<rnd>.md` and -> its path."""
    text = "\n".join([f"# PR findings of stage {stage}, round {rnd}", "", BRIEF_HEADER, ""] + [_block(a_dir, a) for a in alerts])
    # work_path places a name by its prefix; this name has none, so pass the reports subdir as the stage dir (as save_audit_reply does for its audits)
    stage_dir = os.path.join(a_dir, WORK_DIR, stage)
    path = work_path(os.path.join(stage_dir, REPORTS_SUBDIR), f"pr-findings-{rnd}.md", create=True)
    write_text(path, text)
    return path


def seen_keys(a_dir: str, stage: str) -> set:
    """-> the review-comment keys reported in earlier rounds of STAGE; empty when none or the file cannot be read."""
    try:
        with open(work_path(os.path.join(a_dir, WORK_DIR, stage), SEEN_FILE), encoding="utf-8") as f:
            return {tuple(k) for k in json.load(f)}
    except (OSError, ValueError, TypeError):
        return set()


def remember_seen(a_dir: str, stage: str, alerts: list[Alert]) -> None:
    """Add the keys of the review-comment ALERTS to those of earlier rounds of STAGE, so a later round does not report them again."""
    keys = seen_keys(a_dir, stage) | {_review_key(a) for a in alerts if a.kind == "review-comment"}
    write_text(work_path(os.path.join(a_dir, WORK_DIR, stage), SEEN_FILE, create=True), json.dumps(sorted(keys)) + "\n")
