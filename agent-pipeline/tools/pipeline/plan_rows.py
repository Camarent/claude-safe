"""The task entries a command may write back to TASKS.md: `write_tasks` rebuilds the task rows from the entries `read_entries` returns,
so a row that `read_entries` cannot read would be gone after the write."""

from .configuration import TASKS_FILE
from .plan_files import BULLET, read_entries, tasks_path
from .plan_phases import PlanError
from .tasks import TASKS_HEADING, form_problem, task_lines, task_row, unread_problem
from .util import read_text


def unreadable_rows(text) -> list[str]:
    """-> the ids of the task rows in the Tasks section of TASKS.md TEXT that the engine runs but BULLET does not match (a manual step row is kept as it is)."""
    if not any(TASKS_HEADING.match(line) for line in text.splitlines()):
        return []  # the old table form: a rewrite keeps the whole text above its new Tasks section
    rows = [(row["id"], line) for line in task_lines(text) if (row := task_row(line)) and "manual" not in row]
    return [tid for tid, line in rows if not BULLET.match(line)]


def entries_to_write(d) -> list[dict]:
    """-> read_entries of stage folder D for a command that writes them back. PlanError, before any write, when TASKS.md has a task row
    that the write would drop, or tasks without `Graph: depends` (an old plan: the write would drop the order its waves gave)."""
    if msg := form_problem(tasks_path(d)) or unread_problem(tasks_path(d)):
        raise PlanError(f"{TASKS_FILE}: {msg}. Nothing is written")
    lost = unreadable_rows(read_text(tasks_path(d)))
    if lost:
        raise PlanError(
            f"{TASKS_FILE} rows not in cs-plan format, a write would drop them: {', '.join(lost)}. Nothing is written; "
            "give each row the form `- task-N <title> - review: task[ - depends: task-M]` first"
        )
    return read_entries(d)
