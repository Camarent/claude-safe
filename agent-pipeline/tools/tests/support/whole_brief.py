"""A dev or reviewer brief as its session reads it, for tests of a sentence and not of the part that holds it."""

from pipeline import briefs


def whole_brief(a, task, role, rework, rid) -> str:
    """-> both parts of the brief: the system text, then the prompt."""
    return f"{briefs.shared_text(a, task, role)}\n{briefs.prompt_for(a, task, role, rework, rid)}"
