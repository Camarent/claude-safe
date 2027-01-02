"""Editing the header fields of a task-N.md file: the field table, the Mode, Test and Depends lines, and the qrun form of a command."""

import re

from .configuration import PINNED_TESTS_FIELD, QRUN_PATTERN, tool_cmd
from .configuration.plan_later import DB_ENV_FIELD
from .plan_phases import PlanError

QRUN = f"{tool_cmd('qrun.py')} -- "
QRUN_HEAD = re.compile(rf"\s*{QRUN_PATTERN}(?:\s|$)")  # a command that already starts with qrun, in the path form or as the cs- wrapper

NO_CHANGE_VALUE = "allowed"  # the only value of the `No-change:` header line
TASK_FIELDS = {
    "title": None,
    "paths": "Predicted paths: ",
    "also": "Also: ",
    "no_change": "No-change: ",
    "pattern": "Pattern: ",
    "test": "Test: ",
    "done": "Done: ",
    "turns": "turns <= ",
    "affected": "Affected tests: ",
    "inputs": "Inputs: ",
    "mode": "Mode: ",
    "pinned": f"{PINNED_TESTS_FIELD}: ",
}
FIELD_OF_HEADER = {(head or "").rstrip(": ").lower(): key for key, head in TASK_FIELDS.items() if head}


def field_key(name) -> str:
    """The TASK_FIELDS key for NAME, which may also be the header as the task file shows it (`Predicted paths`, `Done:`); any other name as it is."""
    plain = name.strip().rstrip(":").lower()
    return plain if plain in TASK_FIELDS or plain == "covers" else FIELD_OF_HEADER.get(plain, name)


MODE_RE = re.compile(r"^Mode:[ \t]*(\S+)[ \t]+([0-7]{3,4})[ \t]*$", re.M)  # one `Mode: <repo-path> <octal>` line; preflight.mode_lines reads it back

DONE_BLOCK = re.compile(r"(?m)^Done: [^\n]*(?:\n(?!turns <= )[^\n]*)*(?=\nturns <= )")
DB_ENV_LINE = re.compile(rf"(?m)^{DB_ENV_FIELD}:.*$")  # a header line that stands behind the Done block and is no part of it


def set_done_block(txt, done) -> tuple[str, int]:
    """-> (task-N.md text whose Done block, up to the turns line, is DONE, the number of blocks found). A `DB env:` line in the block stays."""
    return DONE_BLOCK.subn(lambda m: "\n".join([done, *DB_ENV_LINE.findall(m[0])]), txt, count=1)


def with_qrun(cmd) -> str:
    """-> CMD run through qrun once: unchanged when it already starts with `python3 -I .../qrun.py` or the `cs-qrun` wrapper."""
    return cmd if QRUN_HEAD.match(cmd) else QRUN + cmd


def mode_line(value) -> tuple[str, str]:
    """VALUE `<repo-path> <octal>` -> (repo-path, the `Mode: ` line); a PlanError when VALUE is not one path and one octal mode."""
    line = f"Mode: {value}"
    found = MODE_RE.fullmatch(line)
    if found is None:
        raise PlanError(f"mode {value!r} is not `<repo-path> <octal mode>` (for example `tools/run.sh 755`)")
    return found[1], line


def add_test_line(txt, value) -> str:
    """-> task-N.md text with one more `Test: ` line after the last existing one (a task may run several test commands); a PlanError when it has no
    Test line to follow."""
    found = list(re.finditer(r"(?m)^Test: .*$", txt))
    if not found:
        raise PlanError("cs-plan edit-task: a second --field test value needs a Test line in the task to follow")
    end = found[-1].end()
    return txt[:end] + "\nTest: " + with_qrun(value) + txt[end:]


def replace_test_lines(txt, value, keep_one) -> str:
    """-> task-N.md text whose Test lines (before any ADDENDUM) are the one of the command VALUE. With a blank VALUE and not KEEP_ONE it has none."""
    cut = re.search(r"(?m)^## ADDENDUM", txt)
    head, rest = (txt[: cut.start()], txt[cut.start() :]) if cut else (txt, "")
    line = f"Test: {with_qrun(value)}\n" if value.strip() or keep_one else ""
    lines = iter([line])
    return re.sub(r"(?m)^Test: [^\n]*\n", lambda _: next(lines, ""), head) + rest


def depends_line(deps) -> str:
    """-> the `Depends:` line of a task file (task ids, comma and space), or '' when the task has no dependency."""
    return f"Depends: {', '.join(deps)}\n" if deps else ""


def set_depends_line(txt, deps) -> str:
    """-> task-N.md text whose `Depends:` line equals DEPS: the old line goes, the new one follows the `UI:` line."""
    head, *rest = re.split(r"(?m)^(?=## ADDENDUM)", txt, maxsplit=1)  # a retry addendum is the lead's note, never edited here
    head = re.sub(r"(?m)^Depends: .*\n", "", head, count=1)
    head = re.sub(r"(?m)^UI: [^\n]*\n", lambda m: m[0] + depends_line(deps), head, count=1)
    return head + "".join(rest)
