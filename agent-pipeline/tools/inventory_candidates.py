#!/usr/bin/env python3
"""Print the decision candidates of Python files, one line each: `path:line symbol kind`.

    python3 -I agent-pipeline/tools/inventory_candidates.py FILE...

Kinds, found with ast:
- regex: a call of re.compile, match, search, fullmatch, findall, finditer or sub
- string: ==, != or in with a str literal on either side; a startswith or endswith call
- order: a for loop over reversed(...) or over a [::-1] slice; an index of [-1]
symbol is the enclosing def or class (Class.method); `<module>` at top level.
A file that cannot be read or does not parse is named on stderr; the exit status is 1.
Stdlib only."""

import ast
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

REGEX_CALLS = frozenset(("compile", "match", "search", "fullmatch", "findall", "finditer", "sub"))
STRING_CALLS = frozenset(("startswith", "endswith"))
STRING_OPS = (ast.Eq, ast.NotEq, ast.In)
MODULE_SYMBOL = "<module>"


class Candidate(NamedTuple):
    line: int
    symbol: str
    kind: str


def _is_str(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _is_minus_one(node: ast.expr) -> bool:
    return isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant) and node.operand.value == 1


def _is_reversed_iter(node: ast.expr) -> bool:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "reversed":
        return True
    return isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice) and node.slice.step is not None and _is_minus_one(node.slice.step)


class _Finder(ast.NodeVisitor):
    def __init__(self) -> None:
        self.found: list[Candidate] = []
        self._scope: list[str] = []

    def _enter(self, node: ast.AST, name: str) -> None:
        self._scope.append(name)
        self.generic_visit(node)
        self._scope.pop()

    def _add(self, node: ast.expr | ast.stmt, kind: str) -> None:
        symbol = ".".join(self._scope) or MODULE_SYMBOL
        self.found.append(Candidate(node.lineno, symbol, kind))

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._enter(node, node.name)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._enter(node, node.name)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._enter(node, node.name)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Attribute):
            if isinstance(func.value, ast.Name) and func.value.id == "re" and func.attr in REGEX_CALLS:
                self._add(node, "regex")
            elif func.attr in STRING_CALLS:
                self._add(node, "string")
        self.generic_visit(node)

    def visit_Compare(self, node: ast.Compare) -> None:
        operands = [node.left, *node.comparators]
        for op, left, right in zip(node.ops, operands[:-1], operands[1:], strict=True):
            if isinstance(op, STRING_OPS) and (_is_str(left) or _is_str(right)):
                self._add(node, "string")
                break
        self.generic_visit(node)

    def _visit_loop(self, node: ast.For | ast.AsyncFor) -> None:
        if _is_reversed_iter(node.iter):
            self._add(node, "order")
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        self._visit_loop(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self._visit_loop(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        if _is_minus_one(node.slice):
            self._add(node, "order")
        self.generic_visit(node)


def find_candidates(text: str, filename: str) -> list[Candidate]:
    """Candidates of one Python source text, in line order. Raises SyntaxError or ValueError when text does not parse."""
    finder = _Finder()
    finder.visit(ast.parse(text, filename=filename))
    return sorted(finder.found, key=lambda candidate: candidate.line)


def main(argv: Sequence[str]) -> int:
    status = 0
    for name in argv:
        try:
            text = Path(name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as err:
            print(f"{name}: cannot read: {err}", file=sys.stderr)
            status = 1
            continue
        try:
            found = find_candidates(text, name)
        except (SyntaxError, ValueError) as err:
            print(f"{name}: does not parse: {err}", file=sys.stderr)
            status = 1
            continue
        for candidate in found:
            print(f"{name}:{candidate.line} {candidate.symbol} {candidate.kind}")
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
