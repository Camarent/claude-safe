"""The project's test commands (`affected_test_cmd`): one command string, or a map of file pattern to command. It says which command runs which test
file; every step that runs named test files asks here. It knows no language and no folder: the project's patterns decide."""

import fnmatch
import os
import shlex

from .changed_select import has_test_name, shell_argv, split
from .configuration import EMPTY_RUN_EXITS

FILES_SLOT = "{files}"
NO_COMMAND = "no command takes it"
OVER_LIMIT = "over the limit of {limit} files"
NOTHING_RAN = "its command found nothing to run"
NOT_NAMED = "its command ran, but takes no file names"
NO_RUNNER = "the runner of its command is not installed"
NOT_RUN_PREFIX = "Test files not run: "  # the line of a step report that lists them; the reviewer brief carries it
MIXED_HINT = (
    "`affected_test_cmd` of pipeline.local.json is one command for every test file; "
    "if it cannot run this file type, set a map of file pattern to command, as `test_files` of pipeline.json is"
)


def command_list(value) -> list[str]:
    """-> every command of the setting VALUE (string, map or None), in order."""
    return list(value.values()) if isinstance(value, dict) else [value] if value else []


def red_note(value, note) -> str:
    """-> the text NOTE of a red run of the setting VALUE, with MIXED_HINT when VALUE is one command string."""
    return f"{note}\n{MIXED_HINT}" if isinstance(value, str) else note


def is_test_file(value, path) -> bool:
    """-> True when the repo path PATH is a test file of a project with the setting VALUE: it has a test file name, and a pattern of the map takes it.
    A pattern alone does not say it (`*.py` also takes the sources); one command string or no setting has no pattern to ask."""
    return has_test_name(path) and (not isinstance(value, dict) or any(fnmatch.fnmatchcase(path, pattern) for pattern in value))


def command_of(value, path) -> str:
    """-> the command VALUE gives the test file PATH, "" when none: the first pattern that matches (`*` also matches `/`). A shell string
    (`bash -c '... {files}'`) takes no file arguments, so it counts as none."""
    cmd = next((c for pattern, c in value.items() if fnmatch.fnmatchcase(path, pattern)), "") if isinstance(value, dict) else value or ""
    return "" if shell_argv(split(cmd)) else cmd


def grouped(value, files, limit=None) -> tuple[list[tuple[str, list[str]]], dict[str, str]]:
    """-> ([(command, its files)], {file not run: reason}) for the test files FILES (repo paths), at most LIMIT of them. A single command string gets
    one call per file extension: a runner that ignores the files it does not know then runs nothing in that call, instead of hiding them in a
    green call of other files."""
    groups: dict[tuple[str, str], list[str]] = {}
    left: dict[str, str] = {}
    taken = 0
    for path in files:
        cmd = command_of(value, path)
        if not cmd or (limit is not None and taken >= limit):
            left[path] = OVER_LIMIT.format(limit=limit) if cmd else NO_COMMAND
            continue
        taken += 1
        ext = os.path.splitext(path)[1] if value == cmd and FILES_SLOT in cmd else ""
        groups.setdefault((cmd, ext), []).append(path)
    return [(cmd, names) for (cmd, _ext), names in groups.items()], left


def missing_runner(cmd, err) -> bool:
    """-> True when ERR says that the first word of the command line CMD is no program on this host. Only this start error is clear: an exit code 127 or
    a "not found" text can come from the tests themselves."""
    return isinstance(err, FileNotFoundError) and err.filename == next(iter(split(cmd)), None)


def nothing_ran(code, files) -> bool:
    """-> True when the exit CODE of a test run of FILES says that no test ran (EMPTY_RUN_EXITS, by file extension). False without files, and when one file
    has an extension whose runners give the code another meaning."""
    return bool(files) and all(code in EMPTY_RUN_EXITS.get(os.path.splitext(f)[1], ()) for f in files)


def filled(cmd, files) -> str:
    """-> the command line of CMD with its {files} set to FILES, shell quoted."""
    return cmd.replace(FILES_SLOT, " ".join(shlex.quote(f) for f in files))


def not_run_line(left) -> str:
    """-> the one report line that names each file of LEFT ({file: reason}), "" when it is empty."""
    return NOT_RUN_PREFIX + ", ".join(f"{path} ({why})" for path, why in left.items()) if left else ""
