"""The `ui` flag of a stage: the TASKS.md flags line, the `UI:` task line and the title token, and the stage-head edit mark_ui makes."""

import re

from .configuration import is_ui_path
from .plan_files import tasks_path
from .util import read_text, write_text

FLAGS_LINE_RE = re.compile(r"^([ \t]*flags[ \t]*:.*)$", re.I | re.M)  # same line parse_flags reads
UI_TOKEN_RE = re.compile(r"(?<![\w-])ui(?![\w-])", re.I)  # a standalone `ui` token; `no-ui` is not one
NO_UI_RE = re.compile(r"(?<![\w-])no-ui(?![\w-])", re.I)  # the owner's opt-out: a `no-ui` token on any flags line
UI_YES_RE = re.compile(r"^[ \t]*UI[ \t]*:[ \t]*yes\b", re.I | re.M)  # `UI: yes` is the other spelling of the ui flag
UI_NO_RE = re.compile(r"^[ \t]*UI[ \t]*:[ \t]*no\b", re.I | re.M)  # `UI: no` opts a task out of the ui flag
TITLE_UI_YES_RE = re.compile(
    r"\b" + UI_YES_RE.pattern.removeprefix(r"^[ \t]*"), re.I
)  # UI_YES_RE without its line anchor, with a leading word boundary: a title may hold the token mid-text, but not inside a word like GUI


def declared_ui(text) -> str | None:
    """-> 'yes' or 'no' for the task file `UI:` line in text, None when it has none."""
    if UI_YES_RE.search(text):
        return "yes"
    if UI_NO_RE.search(text):
        return "no"
    return None


def title_says_ui(title) -> bool:
    """True when a task title carries the `UI: yes` token anywhere in it."""
    return TITLE_UI_YES_RE.search(title) is not None


def opted_out(head) -> bool:
    """True when a flags line of the TASKS.md text HEAD has the `no-ui` token: the stage has UI files and wants no web test and no UX audit."""
    return any(NO_UI_RE.search(f.group(1)) for f in FLAGS_LINE_RE.finditer(head))


def mark_ui(d, paths, cfg, declared=False) -> None:
    """Set the `ui` flag and a `UI: yes` line in the TASKS.md head when a path matches a ui_paths glob of cfg, or the task is DECLARED one. Idempotent.
    A `no-ui` token leaves the head as it is."""
    if not declared and not any(is_ui_path(p, cfg) for p in paths):
        return
    head, sep, tail = read_text(tasks_path(d)).partition("## Tasks")
    if opted_out(head):
        return
    m = FLAGS_LINE_RE.search(head)
    if m is None:
        head = f"flags: ui\n{head}"
    elif not UI_TOKEN_RE.search(m.group(1)):
        head = head[: m.end()] + " ui" + head[m.end() :]
    if not UI_YES_RE.search(head):
        head = head.rstrip() + "\nUI: yes\n\n"
    write_text(tasks_path(d), head + sep + tail)
