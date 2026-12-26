"""plan.py check: one line per problem across Plan.md, TASKS.md, the task files and the Graph."""

from .plan_problem import ERROR, Problem


def errors_of(probs) -> list[str]:
    """PROBS whose kind is an error in plan_problem.KIND_LEVELS: the warning kinds (`combine:`, `size:`, `neg:`, `tests-use:`, ...) never fail a check; an unknown kind is an error."""
    return [p for p in probs if Problem.parse(p).level == ERROR]
