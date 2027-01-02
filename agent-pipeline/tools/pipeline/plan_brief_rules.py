"""The planner brief rules: blocks of text (task limit, task size, accepted Test-line forms, path rule, empty checklist form) built with the configured
values, and the rules of the check by kind. `cs-plan rules` prints them, the planner's pack holds them."""

from .configuration import WORK_DIR
from .configuration.plan_tool import KIND_RULES, REFUSAL_RULES, REPORT_ESCALATE_EXAMPLE, REPORT_EXAMPLE, REPORT_RULE, TASK_FILES_HINT, TASK_LINES_HINT
from .plan_allowed import test_forms
from .plan_limit_rule import limit_rule_text


def _limit_block(cfg) -> str:
    """-> the task-limit rule: the stage form and the phase form, both with their configured values."""
    return f"Task limit: {limit_rule_text(cfg, False)}. Inside a phases/ folder: {limit_rule_text(cfg, True)}."


def _size_block() -> str:
    """-> the size hint of a task: advice, no check holds a plan to it."""
    return (
        f"Task size, advice only: a task above {TASK_FILES_HINT} predicted files or about {TASK_LINES_HINT} changed lines tends to need rework. Split it where "
        "the work allows; keep it whole where a split would cut one change in two."
    )


def _test_form_block(cfg) -> str:
    """-> the Test-line forms this project accepts and refuses, as the check itself judges them (plan_allowed.test_forms)."""
    accepted, refused = test_forms(cfg)
    return (
        "Test line: one command, `cs-plan` puts `cs-qrun --` before it; several commands are several Test lines, never a chain or a shell string. Quote a "
        "glob. "
        "A test file the task creates is in its Predicted paths.\n"
        f"Accepted here, for example: {_spans(accepted)}.\nRefused here: {_spans(refused)}."
    )


def _spans(commands) -> str:
    return ", ".join(f"`{cmd}`" for cmd in commands) or "none"


def _path_block() -> str:
    """-> the path rule: tracked paths stay relative, the work dir paths are absolute; a report task names its Outputs folder."""
    return f"Tracked paths stay relative; {WORK_DIR} paths are absolute. A Type: report task names its Outputs folder."


def _empty_checklist_block() -> str:
    """-> the empty checklist form."""
    return "Empty checklist: write one `none:` line with the reason in place of the items."


def brief_rules(cfg) -> str:
    """-> the planner brief rule blocks, one per line; the limit block reads the `max_tasks` and `phase_size` values of CFG."""
    return "\n".join(
        [
            _limit_block(cfg),
            _size_block(),
            _test_form_block(cfg),
            _path_block(),
            _empty_checklist_block(),
        ]
    )


def check_rules() -> str:
    """-> the rule behind each kind of check error, what the plan commands ask of their input (the texts the check and the refusals print), and the
    form of the planner's report."""
    kinds = [f"- `{kind}`: {rule}" for kind, rule in KIND_RULES.items()]
    inputs = [f"- {rule}" for rule in REFUSAL_RULES.values()]
    report = [REPORT_RULE, *(f"```\n{text}```" for text in (REPORT_EXAMPLE, REPORT_ESCALATE_EXAMPLE))]
    return "\n".join(["Errors of `cs-plan check`, by kind:", *kinds, "", "Input of the plan commands:", *inputs, "", *report, ""])


def planner_rules(cfg) -> str:
    """-> every rule a planner needs, for a project with the settings CFG."""
    return f"{brief_rules(cfg)}\n\n{check_rules()}"
