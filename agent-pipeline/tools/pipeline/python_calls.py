"""Python text on a command line (`python3 -c TEXT`): the calls it holds and the commands it starts, as far as its literals tell."""

import ast
import shlex
import warnings
from collections.abc import Iterator

SHELL_CALLS = ("system", "popen", "run", "call", "check_call", "check_output", "Popen")  # os and subprocess functions that start a command
MORE_SHELL_CALLS = ("getoutput", "getstatusoutput", "spawn", "create_subprocess_shell")  # further ones, of subprocess, pty and asyncio
ARGV_CALLS = ("exec", "spawn", "posix_spawn", "create_subprocess_exec")  # names that start so take the program first, then its words

NAMED_CALLS = ("execl", "spawnl")  # those of them that take each word as an argument


def parse_code(code: str) -> ast.Module:
    """-> the tree of the python text CODE, without the warnings the parser prints (an invalid escape): a guard keeps its stderr for its reason.
    Raises SyntaxError or ValueError for text that is no python."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ast.parse(code)


def bound_values(tree: ast.AST) -> dict[str, list[ast.expr]]:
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


def strings(node: ast.expr, bound: dict[str, list[ast.expr]], seen: frozenset[str] = frozenset()) -> Iterator[str]:
    """-> the string constants of the expression NODE, those of the names it uses included."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            yield sub.value
        elif isinstance(sub, ast.Name) and sub.id not in seen:
            for value in bound.get(sub.id, []):
                yield from strings(value, bound, seen | {sub.id})


def call_name(call: ast.Call) -> str:
    """-> the last name of what CALL calls: `run` of subprocess.run(...)."""
    return call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")


def _commands(node: ast.expr, bound: dict[str, list[ast.expr]], depth: int = 3) -> Iterator[str]:
    """-> the command lines the argument NODE may hold: a list is one command, each word quoted; a name stands for its values (DEPTH steps)."""
    if isinstance(node, (ast.List, ast.Tuple)):
        yield shlex.join(word for e in node.elts if (word := "".join(strings(e, bound))))
    elif isinstance(node, ast.Name) and depth:
        for value in bound.get(node.id, []):
            yield from _commands(value, bound, depth - 1)
    else:
        yield " ".join(strings(node, bound))


def _call_commands(call: ast.Call, bound: dict[str, list[ast.expr]]) -> list[str]:
    """-> the command lines CALL starts, [] when it calls none of SHELL_CALLS, MORE_SHELL_CALLS and ARGV_CALLS."""
    name = call_name(call)
    if name in (*SHELL_CALLS, *MORE_SHELL_CALLS):
        given = [*call.args[:1], *(k.value for k in call.keywords if k.arg in ("args", "cmd", "command"))]
        return [text for node in given for text in _commands(node, bound)]
    if not name.startswith(ARGV_CALLS):
        return []
    lists = [node for node in call.args if isinstance(node, (ast.List, ast.Tuple, ast.Name))]
    words = [word for node in call.args for word in strings(node, bound)]
    unnamed = [words[:1] + words[2:]] if name.startswith(NAMED_CALLS) else []  # os.execl(path, arg0, ...): arg0 is the name the program sees
    return [*(text for node in lists for text in _commands(node, bound)), *map(shlex.join, (words, *unnamed))]


def started_commands(code: str) -> list[str]:
    """-> the command lines the python text CODE starts through os, subprocess, pty or asyncio, its literals only: a word the text computes is left out.
    [] for text that is no python."""
    try:
        tree = parse_code(code)
    except (SyntaxError, ValueError):
        return []
    bound = bound_values(tree)
    calls = (node for node in ast.walk(tree) if isinstance(node, ast.Call))
    return [text for call in calls for text in _call_commands(call, bound) if text.strip()]
