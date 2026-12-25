"""Line cites of the decision inventory fragments: the symbol lookup, the cite check and the repoint command.

Run from the repo root: `python3 -I agent-pipeline/tools/tests/decision_cites.py [--fix] FRAGMENT...` lists the cite problems of the given fragments and exits 1 when there is one. `--fix` moves each wrong numeric cite of a Python row to the def line of its nearest span; a second run changes nothing.
Stdlib only, so the command runs under -I. test_decision_inventory.py imports the lookup and the row parser from here."""

import argparse
import ast
import re
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import NamedTuple

HEADER = ["path:line", "symbol", "kind", "decides", "field", "phase", "status"]
CITED_STATUSES = ("open", "keep")
REPOINT = "python3 -I agent-pipeline/tools/tests/decision_cites.py --fix FRAGMENT"
_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_NUMBER = re.compile(r"[0-9]+")
_BLOCKS = (ast.If, ast.Try, ast.With, ast.AsyncWith)


class Span(NamedTuple):
    """Lines of one Python definition: first is its first decorator line (or the def line), def_line the def line, last its last body line."""

    first: int
    def_line: int
    last: int


def _cells(line: str) -> list[str]:
    """Split one table line into stripped cells; an escaped pipe stays inside its cell."""
    body = line.strip()[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return [cell.strip().strip("`").strip() for cell in _UNESCAPED_PIPE.split(body)]


def _flatten(body: list[ast.stmt]) -> Iterator[ast.stmt]:
    """Statements of body, descending into if, try and with blocks."""
    for node in body:
        yield node
        if isinstance(node, _BLOCKS):
            for field in ("body", "orelse", "finalbody"):
                yield from _flatten(getattr(node, field, []))
            for handler in getattr(node, "handlers", []):
                yield from _flatten(handler.body)


def _bound_names(target: ast.expr) -> set[str]:
    """Names an assignment target binds, tuple, list and starred unpacking included."""
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        return set().union(*(_bound_names(elt) for elt in target.elts))
    if isinstance(target, ast.Starred):
        return _bound_names(target.value)
    return set()


def _word_in(symbol: str, text: str) -> bool:
    """True when symbol occurs in text as a whole word; an empty symbol never matches."""
    return bool(symbol) and re.search(rf"(?<!\w){re.escape(symbol)}(?!\w)", text) is not None


def _is_repo_file(path: str, repo_root: Path) -> bool:
    """True when path is a repo-relative name of a file inside the repo."""
    file = repo_root / path
    return not Path(path).is_absolute() and file.resolve().is_relative_to(repo_root.resolve()) and file.is_file()


def symbol_spans(path: Path, symbol: str) -> list[Span]:
    """Span of each Python definition of symbol (Class.member allowed). Empty for a non-Python file, a file that does not parse, or a missing symbol."""
    if path.suffix != ".py" or not symbol:
        return []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []
    scope: list[ast.stmt] = tree.body
    *classes, name = symbol.split(".")
    for class_name in classes:
        owner = next((n for n in _flatten(scope) if isinstance(n, ast.ClassDef) and n.name == class_name), None)
        if owner is None:
            return []
        scope = owner.body
    spans: list[Span] = []
    for node in _flatten(scope):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            first = min([node.lineno, *(dec.lineno for dec in node.decorator_list)])
            spans.append(Span(first, node.lineno, node.end_lineno or node.lineno))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(name in _bound_names(target) for target in targets):
                spans.append(Span(node.lineno, node.lineno, node.end_lineno or node.lineno))
    return spans


def _symbol_defined(path: Path, symbol: str) -> bool:
    """True when symbol is a def, class or assigned name in a Python file (Class.member allowed), or a whole word elsewhere."""
    if path.suffix != ".py":
        return _word_in(symbol, path.read_text(encoding="utf-8"))
    return bool(symbol_spans(path, symbol))


def _span_text(spans: Sequence[Span]) -> str:
    return " and ".join(f"lines {span.first}-{span.last}" for span in spans)


def _nearest(spans: Sequence[Span], line: int) -> Span:
    """The span with the fewest lines between it and line."""
    return min(spans, key=lambda span: max(span.first - line, line - span.last, 0))


def _check_cite(cells: Sequence[str], repo_root: Path) -> tuple[str | None, int | None]:
    """Problem of the line cite of one row, and the def line to repoint it to. (None, None) when the cite holds or the row is not checked."""
    path_cell, symbol, _kind, _decides, _field, _phase, status = cells
    rel, _colon, cited = path_cell.rpartition(":")
    if status not in CITED_STATUSES or not rel or not _is_repo_file(rel, repo_root):
        return None, None
    file = repo_root / rel
    if file.suffix != ".py":
        lines = file.read_text(encoding="utf-8").splitlines()
        held = _NUMBER.fullmatch(cited) is not None and 0 < int(cited) <= len(lines) and _word_in(symbol, lines[int(cited) - 1])
        if held:
            return None, None
        return f"{path_cell}: cited row {cited!r} does not hold the symbol {symbol} of this non-Python file; set the number by hand", None
    spans = symbol_spans(file, symbol)
    if not spans:
        return None, None
    if _NUMBER.fullmatch(cited) is None:
        return f"{path_cell}: cite {cited!r} is not a line number; set it by hand to one of {_span_text(spans)} of {symbol}", None
    line = int(cited)
    if any(span.first <= line <= span.last for span in spans):
        return None, None
    problem = f"{path_cell}: line {line} is outside the span of {symbol} ({_span_text(spans)}); repoint with `{REPOINT}`"
    return problem, _nearest(spans, line).def_line


def line_problem(cells: Sequence[str], repo_root: Path) -> str | None:
    """Problem with the line cite of one open or keep row, or None. A converted row is not checked."""
    return _check_cite(cells, repo_root)[0]


def repoint_line(cells: Sequence[str], repo_root: Path) -> int | None:
    """Def line of the span nearest the wrong numeric cite of a Python row, or None when the row needs no repoint."""
    return _check_cite(cells, repo_root)[1]


def fragment_problems(text: str, repo_root: Path, name: str) -> list[str]:
    """Line cite problems of the table rows of one fragment, each prefixed with the fragment name."""
    problems: list[str] = []
    for line in text.splitlines():
        cells = _cells(line) if line.strip().startswith("|") else []
        if len(cells) == len(HEADER):
            problem = line_problem(cells, repo_root)
            if problem is not None:
                problems.append(f"{name}: {problem}")
    return problems


def fix_text(text: str, repo_root: Path) -> str:
    """Text with each repointable cite moved to its def line. Only the number after the last colon of the first cell changes; other bytes stay."""
    lines = text.split("\n")
    for index, line in enumerate(lines):
        cells = _cells(line) if line.strip().startswith("|") else []
        target = repoint_line(cells, repo_root) if len(cells) == len(HEADER) else None
        if target is None:
            continue
        rel, _colon, cited = cells[0].rpartition(":")
        cite = re.compile(rf"^(\|\s*`?{re.escape(rel)}:){cited}(`?\s*\|)")
        lines[index] = cite.sub(rf"\g<1>{target}\g<2>", line, count=1)
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the line cites of decision inventory fragments; run from the repo root.")
    parser.add_argument("--fix", action="store_true", help="repoint each wrong numeric cite of a Python row to the def line of its nearest span")
    parser.add_argument("fragments", nargs="+", type=Path, metavar="FRAGMENT")
    args = parser.parse_args(argv)
    root = Path.cwd()
    problems: list[str] = []
    for fragment in args.fragments:
        text = fragment.read_bytes().decode("utf-8")
        if args.fix:
            fixed = fix_text(text, root)
            if fixed != text:
                fragment.write_bytes(fixed.encode("utf-8"))
                text = fixed
        problems.extend(fragment_problems(text, root, fragment.name))
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
