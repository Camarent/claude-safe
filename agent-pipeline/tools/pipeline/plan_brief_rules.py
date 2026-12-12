"""The planner brief rules: four blocks of text (task limit, accepted Test-line forms, Done path rule, empty checklist form) built with the configured values."""

from .configuration import WORK_DIR
from .plan_limit_rule import limit_rule_text


def _limit_block(cfg) -> str:
    """-> the task-limit rule: the stage form and the phase form, both with their configured values."""
    return f"Task limit: {limit_rule_text(cfg, False)}. Inside a phases/ folder: {limit_rule_text(cfg, True)}."


def _test_form_block() -> str:
    """-> the accepted Test-line forms."""
    return (
        "Test line forms accepted: a quoted glob (e.g. `'*test_x*.py'`), or the dev script test form "
        "`scripts/dev.sh test <file>` naming a file the task creates when its Predicted paths list it. "
        "Never a venv python runner. Wrap a shell chain in the cs-qrun bash -c form "
        "(`cs-qrun -- bash -c '...'`), never bare `bash -c`."
    )


def _done_path_block() -> str:
    """-> the one Done path rule."""
    return (
        "Done paths: name each file by its full repo-relative Predicted path, or by a unique basename. "
        f"Tracked paths stay relative; {WORK_DIR} paths are absolute. "
        "A Type: report task names its Outputs folder."
    )


def _empty_checklist_block() -> str:
    """-> the empty checklist form."""
    return "Empty checklist: write one `none:` line with the reason in place of the items."


def brief_rules(cfg) -> str:
    """-> the four planner brief rule blocks, one per line; the limit block reads the `max_tasks` and `phase_size` values of CFG."""
    return "\n".join(
        [
            _limit_block(cfg),
            _test_form_block(),
            _done_path_block(),
            _empty_checklist_block(),
        ]
    )
