"""Stage-level repo rules of plan check: `mode-644` (a Predicted script tracked as 100644 with no Mode line) and `const-drift` (a Done line sets an UPPER_NAME that a tracked Python file assigns a different string to, and no task line quotes the old value). Both are errors. A folder that is no git work tree gives no problem."""

import ast
import os
import re
import subprocess

from . import gitx
from .plan_files import MODE_RE, task_paths
from .task_text import _outside_fences
from .util import read_text

DONE_ASSIGN_RE = re.compile(r"\b([A-Z][A-Z0-9_]*)='([^'\n]*)'")  # `NAME='value'` in a Done line
DONE_HEAD_RE = re.compile(r"^Done:")  # the Done field line; its block runs on the continuation lines below it
CRITERION_RE = re.compile(r"^C\d+:")  # a criterion line under Done: a field-like line that stays in the block
FIELD_RE = re.compile(r"^[A-Za-z][\w ]*:")  # any other field line ends the Done block
TURNS_RE = re.compile(r"^turns <=")  # the turns field ends the Done block
TEMPLATE_LINE_RE = re.compile(r"^(?:turns <=|Reply in )")  # task template lines: their words quote no value
PLAIN_FILE_MODE = "100644"  # the index mode of a tracked file without the executable bit


def tracked_files(repo):
    """-> [(index mode, path)] of the git index of REPO; None when REPO is no git work tree or git fails."""
    try:
        top = gitx.run(repo, "rev-parse", "--show-toplevel")
        if top.returncode != 0 or os.path.realpath(top.stdout.strip()) != os.path.realpath(repo):
            return None
        listed = gitx.run(repo, "ls-files", "-s", "-z")  # -z: non-ASCII paths come unquoted
    except (OSError, subprocess.TimeoutExpired):  # git missing or hung: no repo facts, no problem
        return None
    if listed.returncode != 0:
        return None
    rows = []
    for row in filter(None, listed.stdout.split("\0")):
        meta, _, path = row.partition("\t")
        rows.append((meta.split(" ")[0], path))
    return rows


def _has_shebang(path) -> bool:
    """-> True when the file at PATH starts with `#!`; False when it cannot be read."""
    try:
        with open(path, "rb") as f:
            return f.read(2) == b"#!"
    except OSError:
        return False


def mode_644_problems(d, ents, repo, tracked) -> list[str]:
    """`mode-644:` errors: one per task of ENTS and Predicted path that TRACKED (from tracked_files of REPO) lists as 100644, whose file starts with `#!`, and whose task file has no Mode line for it. The message gives the `--mode` argument."""
    if tracked is None:
        return []
    modes = {path: mode for mode, path in tracked}
    probs = []
    for e in ents:
        text = read_text(os.path.join(d, e["id"] + ".md"))
        with_mode = {m[1] for m in MODE_RE.finditer(text)}
        for path in task_paths(d, e["id"]):
            if modes.get(path) != PLAIN_FILE_MODE or path in with_mode or not _has_shebang(os.path.join(repo, path)):
                continue
            probs.append(f'mode-644: {e["id"]}: {path} is tracked as 100644 and starts with #!: add a Mode line for it: --mode "{path} 644"')
    return probs


def _done_lines(text) -> list[str]:
    """-> the lines of every Done block of TEXT, outside fences: the Done line's value, then its continuation lines up to a blank line, the turns field or the next field line."""
    out, on = [], False
    for line in _outside_fences(text).splitlines():
        if DONE_HEAD_RE.match(line):
            on = True
            out.append(line[len("Done:") :])
        elif not on:
            continue
        elif not line.strip() or TURNS_RE.match(line) or (FIELD_RE.match(line) and not CRITERION_RE.match(line)):
            on = False
        else:
            out.append(line)
    return out


def _done_assignments(text) -> list[tuple[str, str]]:
    """-> (NAME, value) for each `NAME='value'` in the Done block of TEXT, in file order."""
    return [(m[1], m[2]) for line in _done_lines(text) for m in DONE_ASSIGN_RE.finditer(line)]


def _quotes(old, text) -> bool:
    """-> True when TEXT quotes the value OLD: as a quoted literal, or as a whole token (not inside a longer word, path or number). An empty OLD needs `''` or `""`."""
    if old == "":
        return re.search(r"''|\"\"", text) is not None
    return re.search(rf"(?<![\w.-]){re.escape(old)}(?![\w-]|\.\w)", text) is not None


def _py_string_constants(repo, tracked, names) -> dict[str, list[tuple[str, str]]]:
    """-> {NAME: [(path, value)]}: each tracked .py file's string assignment to a NAME in NAMES, parsed with ast. A file that cannot be read or parsed is skipped."""
    found: dict[str, list[tuple[str, str]]] = {}
    for _, path in tracked:
        if not path.endswith(".py"):
            continue
        try:
            with open(os.path.join(repo, path), encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=path)
        except (OSError, SyntaxError, ValueError):  # ValueError covers UnicodeDecodeError and NUL bytes
            continue
        for node in ast.walk(tree):
            if not (isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
                continue
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name) and target.id in names:
                    found.setdefault(target.id, []).append((path, node.value.value))
    return found


def const_drift_problems(d, ents, repo, tracked) -> list[str]:
    """`const-drift:` errors: a Done block of ENTS sets `NAME='new'`, a tracked .py file (from TRACKED, the tracked_files of REPO) assigns NAME a different string `old`, and no line of that task file quotes `old`. The message names the file and both values."""
    if tracked is None:
        return []
    texts = {e["id"]: read_text(os.path.join(d, e["id"] + ".md")) for e in ents}
    assigned = {e["id"]: _done_assignments(texts[e["id"]]) for e in ents}
    names = {name for pairs in assigned.values() for name, _ in pairs}
    if not names:
        return []
    consts = _py_string_constants(repo, tracked, names)
    probs = []
    for e in ents:
        quotable = "\n".join(line for line in texts[e["id"]].splitlines() if not TEMPLATE_LINE_RE.match(line))
        for name, new in assigned[e["id"]]:
            for path, old in consts.get(name, []):
                if old == new or _quotes(old, quotable):
                    continue
                probs.append(
                    f"const-drift: {e['id']}: Done sets {name}='{new}' but {path} assigns {name}='{old}': quote the existing value in the task or use it"
                )
    return probs
