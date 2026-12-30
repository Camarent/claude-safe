"""Python and script text on a command line (`-c TEXT`, a heredoc body): does it change the backlog queue file? Read by cmd_guard_queue."""

import ast
import os
import re
from collections.abc import Callable, Iterator

from pipeline.configuration import BACKLOG_NOTES_PATH
from pipeline.configuration.backlog import QUEUE_CODE_WRITE

QUEUE_NAME = os.path.basename(BACKLOG_NOTES_PATH)
WRITE_MODE = re.compile(r"[wax+]")
OPEN_MODULES = ("io", "codecs", "gzip")  # modules whose open() takes the path first, like the built-in one
RECEIVER_WRITES = ("write_text", "write_bytes", "unlink", "touch")  # pathlib methods that change the file they are called on
MOVES = ("replace", "rename")  # os functions and pathlib methods: both paths change
PATH_WRITES = (*MOVES, "remove", "unlink", "truncate", "move")  # os and shutil functions that change every path they are given
SHELL_CALLS = ("system", "popen", "run", "call", "check_call", "check_output", "Popen")  # os and subprocess functions that start a command


def names_queue(text: str) -> bool:
    """-> True when the path TEXT is the queue file: it ends in BACKLOG_NOTES_PATH, or is its bare file name."""
    path = os.path.normpath(text)
    return path in (BACKLOG_NOTES_PATH, QUEUE_NAME) or path.endswith("/" + BACKLOG_NOTES_PATH)


def _values(tree: ast.AST) -> dict[str, list[ast.expr]]:
    """-> the expressions each plain name of TREE is bound to by an assignment or a for loop."""
    bound: dict[str, list[ast.expr]] = {}
    for node in ast.walk(tree):
        targets, value = [], None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr, ast.For)):
            targets, value = [node.target], node.iter if isinstance(node, ast.For) else node.value
        if value is not None:
            for name in (t for t in targets if isinstance(t, ast.Name)):
                bound.setdefault(name.id, []).append(value)
    return bound


def _strings(node: ast.expr, bound: dict[str, list[ast.expr]], seen: frozenset[str] = frozenset()) -> Iterator[str]:
    """-> the string constants of the path expression NODE, those of the names it uses included."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            yield sub.value
        elif isinstance(sub, ast.Name) and sub.id not in seen:
            for value in bound.get(sub.id, []):
                yield from _strings(value, bound, seen | {sub.id})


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


def _name(call: ast.Call) -> str:
    """-> the last name of what CALL calls: `run` of subprocess.run(...)."""
    return call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")


def _method_paths(receiver: ast.expr, name: str, args: list[ast.expr]) -> list[ast.expr]:
    """-> the paths the pathlib method NAME, called on RECEIVER with ARGS, changes."""
    if name in RECEIVER_WRITES:
        return [receiver]
    return [receiver, *args] if name in MOVES and len(args) == 1 else []  # str.replace takes two


def _written(call: ast.Call) -> list[ast.expr]:
    """-> the path expressions CALL writes, moves or removes."""
    receiver, name = call.func.value if isinstance(call.func, ast.Attribute) else None, _name(call)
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
    return " ".join(_strings(call.args[0], bound)) if _name(call) in SHELL_CALLS and call.args else ""


def python_writes(code: str, shell_writes: Callable[[str], bool]) -> bool:
    """-> True when the python text CODE, which names the queue file, may change it. A write to a path whose strings name only other files is none;
    a path nothing tells (an argument, a parameter) counts. SHELL_WRITES judges a command the text starts. Text that is no python: QUEUE_CODE_WRITE."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return script_writes(code)
    bound = _values(tree)
    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
        for path in _written(call):
            found = list(_strings(path, bound))
            if not found or any(names_queue(s) for s in found):
                return True
        if (text := _shell_text(call, bound)) and shell_writes(text):
            return True
    return False


def script_writes(code: str) -> bool:
    """-> True when the text CODE of another language (node, perl, ruby) holds a call that writes, moves or removes a file."""
    return re.search(QUEUE_CODE_WRITE, code) is not None
