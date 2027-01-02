"""Python and script text on a command line (`-c TEXT`, a heredoc body): does it change the backlog queue file? Read by cmd_guard_queue."""

import ast
import os
import re
from collections.abc import Callable

from pipeline.configuration import BACKLOG_NOTES_PATH
from pipeline.configuration.backlog import QUEUE_CODE_WRITE
from pipeline.python_calls import SHELL_CALLS, bound_values, call_name, parse_code, strings

QUEUE_NAME = os.path.basename(BACKLOG_NOTES_PATH)
WRITE_MODE = re.compile(r"[wax+]")
OPEN_MODULES = ("io", "codecs", "gzip")  # modules whose open() takes the path first, like the built-in one
RECEIVER_WRITES = ("write_text", "write_bytes", "unlink", "touch")  # pathlib methods that change the file they are called on
MOVES = ("replace", "rename")  # os functions and pathlib methods: both paths change
PATH_WRITES = (*MOVES, "remove", "unlink", "truncate", "move")  # os and shutil functions that change every path they are given


def names_queue(text: str) -> bool:
    """-> True when the path TEXT is the queue file: it ends in BACKLOG_NOTES_PATH, or is its bare file name."""
    path = os.path.normpath(text)
    return path in (BACKLOG_NOTES_PATH, QUEUE_NAME) or path.endswith("/" + BACKLOG_NOTES_PATH)


def _mode_writes(call: ast.Call, at: int) -> bool:
    """-> True when the open mode of CALL (its argument AT or `mode=`) writes; a mode that is no constant may."""
    mode = next((k.value for k in call.keywords if k.arg == "mode"), call.args[at] if len(call.args) > at else None)
    if mode is None:
        return False
    return not isinstance(mode, ast.Constant) or bool(WRITE_MODE.search(str(mode.value)))


def _open_target(call: ast.Call, receiver: ast.expr | None, module: str) -> list[ast.expr]:
    """-> the path an open() CALL writes, [] when it only reads."""
    if receiver is None or module in OPEN_MODULES:
        return call.args[:1] if _mode_writes(call, 1) else []
    if module == "os":
        return call.args[:1] if "O_RDONLY" not in ast.dump(call) else []
    return [receiver] if _mode_writes(call, 0) else []


def _method_paths(receiver: ast.expr, name: str, args: list[ast.expr]) -> list[ast.expr]:
    """-> the paths the pathlib method NAME, called on RECEIVER with ARGS, changes."""
    if name in RECEIVER_WRITES:
        return [receiver]
    return [receiver, *args] if name in MOVES and len(args) == 1 else []  # str.replace takes two


def _written(call: ast.Call) -> list[ast.expr]:
    """-> the path expressions CALL writes, moves or removes."""
    receiver, name = call.func.value if isinstance(call.func, ast.Attribute) else None, call_name(call)
    module = receiver.id if isinstance(receiver, ast.Name) else ""
    if name == "open":
        return _open_target(call, receiver, module)
    if name.startswith("copy") and (receiver is None or module == "shutil"):
        return call.args[1:2]  # a copy only reads its first path
    if name in PATH_WRITES and (receiver is None or module in ("os", "shutil")):
        return call.args
    return _method_paths(receiver, name, call.args) if receiver is not None else []


def _shell_text(call: ast.Call, bound: dict[str, list[ast.expr]]) -> str:
    """-> the command text CALL starts, "" when it starts none."""
    return " ".join(strings(call.args[0], bound)) if call_name(call) in SHELL_CALLS and call.args else ""


def python_writes(code: str, shell_writes: Callable[[str], bool]) -> bool:
    """-> True when the python text CODE, which names the queue file, may change it. A write to a path whose strings name only other files is none;
    a path nothing tells (an argument, a parameter) counts. SHELL_WRITES judges a command the text starts. Text that is no python: QUEUE_CODE_WRITE."""
    try:
        tree = parse_code(code)
    except (SyntaxError, ValueError):
        return script_writes(code)
    bound = bound_values(tree)
    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
        for path in _written(call):
            found = list(strings(path, bound))
            if not found or any(names_queue(s) for s in found):
                return True
        if (text := _shell_text(call, bound)) and shell_writes(text):
            return True
    return False


def script_writes(code: str) -> bool:
    """-> True when the text CODE of another language (node, perl, ruby) holds a call that writes, moves or removes a file."""
    return re.search(QUEUE_CODE_WRITE, code) is not None
