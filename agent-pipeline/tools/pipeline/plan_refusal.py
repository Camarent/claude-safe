"""The refusals of the plan tool: a call that is refused names every fault it has, each with its rule and an accepted form, so that one retry can fix all."""

from collections.abc import Callable, Iterable
from typing import Any

from .configuration.plan_tool import KIND_RULES, REFUSAL_RULES, RULES_HEAD
from .plan_phases import PlanError
from .plan_problem import Problem


def told(problem: str, rule: str) -> str:
    """-> PROBLEM with the rule RULE (a key of REFUSAL_RULES) and its accepted form."""
    return f"{problem}. Rule: {REFUSAL_RULES[rule]}"


def refuse(problems: Iterable[str]) -> None:
    """Raise one PlanError that holds each of PROBLEMS on a line of its own; nothing when there is none. A rule is printed with its first problem only."""
    lines, seen = [], set[str]()
    for problem in dict.fromkeys(problems):
        text, sep, rule = problem.partition(". Rule: ")
        lines.append(text if rule in seen else text + sep + rule)
        seen |= {rule} - {""}
    if lines:
        raise PlanError("\n".join(lines))


def all_of(*steps: Callable[[], Any]) -> list[Any]:
    """-> the results of STEPS. Each one runs, also after another one was refused; one PlanError then names what all of them refused."""
    results, problems = [], []
    for step in steps:
        try:
            results.append(step())
        except PlanError as e:
            problems += str(e).splitlines()
    refuse(problems)
    return results


def rules_of(problems: Iterable[str]) -> list[str]:
    """-> the rule lines of the kinds of PROBLEMS, each kind once, under a heading; [] when none of them has one."""
    kinds = dict.fromkeys(Problem.parse(p).kind for p in problems)
    lines = [f"- `{kind}`: {KIND_RULES[kind]}" for kind in kinds if kind in KIND_RULES]
    return [RULES_HEAD, *lines] if lines else []
