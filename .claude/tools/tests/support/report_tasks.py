"""Report-task project fixture: a code task and a report task in one stage."""

import os

from tests.support.project import make_project

TABLE2 = (
    "| task | what | owner | price | review |\n|---|---|---|---|---|\n| task-1 | a | dev | 1 | wave 1, haiku |\n| task-2 | b | dev | 1 | wave 1, haiku |\n\n"
    "## Graph\nwave 1: task-1, task-2\n"
)


def write_file(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def two_task_project(config=None):
    """-> project dir: task-1 is a code task, task-2 a report task."""
    d = make_project("no-retro no-audit", config=config)
    sd = os.path.join(d, ".work", "s")
    write_file(os.path.join(sd, "TASKS.md"), TABLE2 + "flags: no-retro no-audit\n")
    write_file(os.path.join(sd, "task-1.md"), "# task-1: code\nUI: no\nWave: W1\n\nPredicted paths: a.py\nTest: true\n")
    write_file(os.path.join(sd, "task-2.md"), "# task-2: report\nType: report\nUI: no\nWave: W1\n\nPredicted paths: out.csv\nTest: python3 -I check.py\n")
    return d
