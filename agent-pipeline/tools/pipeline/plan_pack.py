"""The pack of a planner: what a script knows before the session starts, in one capped file. The size advice, the rules behind each check error (the texts
the check itself prints), what the plan commands ask of their input, the commands of the project, and the code the request names. No model call."""

import os
import re
import time
from collections.abc import Callable

from search.leadparts import definitions
from search.lpcall import lp

from . import gate_hide, plan_shape
from .configuration import (
    AFFECTED_TEST_CMD_KEY,
    ENV_NO_CONTEXT,
    FINAL_GATES_KEY,
    GATES_KEY,
    MERGE_GATES_KEY,
    WORK_DIR,
    project,
    repo_dir,
)
from .configuration.plan_tool import (
    PLAN_PACK_FILE,
    PLAN_PACK_FILES_MAX,
    PLAN_PACK_LOOKUP_S,
    PLAN_PACK_MAX_CHARS,
    PLAN_PACK_NOTE,
    PLAN_PACK_SLICE_LINES,
    PLAN_PACK_SYMBOLS_MAX,
)
from .configuration.public import PUBLIC_HOME_PREFIX
from .exam_code import Ask, Until
from .exam_pack import Piece, Rank, assemble
from .feature_entries import stage_entries
from .plan_brief_rules import check_rules
from .plan_check_repo import tracked_files
from .plan_files import PATH_FILE
from .util import read_text, swallowed, write_text

CITE_RE = re.compile(rf"({PATH_FILE})(?::(\d+))?")  # a file the request names, with the line it cites
SYMBOL_RE = re.compile(r"`([A-Za-z_]\w{2,})(?:\(\))?`")  # a code name in backticks
MOMENTS = ((GATES_KEY, "after each task"), (MERGE_GATES_KEY, "at each merge"), (FINAL_GATES_KEY, "once at the end"))
NOT_STATED = "not stated"


def named_files(goal: str, tracked: list[str]) -> dict[str, list[int]]:
    """-> {tracked file GOAL names: the lines it cites}, in order: a path of TRACKED, or a file name only one of them has."""
    known, by_name = set(tracked), dict[str, list[str]]()
    for path in tracked:
        by_name.setdefault(os.path.basename(path), []).append(path)
    found: dict[str, list[int]] = {}
    for word, line in CITE_RE.findall(goal):
        same = [word] if word in known else by_name.get(word, [])
        if len(same) == 1:
            found.setdefault(same[0], []).extend([int(line)] if line else [])
    return found


def _project_facts(cfg) -> str:
    """-> the commands the project CFG names: its checks by moment, and which command runs a test file. What it does not name reads NOT_STATED."""
    lines = []
    for key, moment in MOMENTS:
        commands = ", ".join(f"`{g['cmd']}`" for g in cfg.get(key) or ())
        lines.append(f"- The pipeline runs {moment}: {commands + '. No Test line runs it.' if commands else NOT_STATED}")
    tests = cfg.get(AFFECTED_TEST_CMD_KEY)
    by_file = [f"- A test file `{pattern}` runs with `{cmd}`." for pattern, cmd in tests.items()] if isinstance(tests, dict) else []
    return "\n".join(lines + (by_file or [f"- The command that runs a test file: {NOT_STATED}"]))


def _no_machine_paths(text: str, repo: str) -> str:
    """-> TEXT with each path below the checkout REPO relative to it, and each home folder as `~`."""
    for root in sorted({os.path.abspath(repo), os.path.realpath(repo)} - {os.sep}, key=len, reverse=True):
        text = re.sub(rf"{re.escape(root)}(/|(?![\w.-]))", lambda m: "" if m[1] else ".", text)
    home = os.path.expanduser("~").rstrip(os.sep)
    own = [re.escape(home)] if os.path.isabs(home) else []
    return re.sub("|".join([*own, rf"{re.escape(PUBLIC_HOME_PREFIX)}[\w.-]+"]) + r"(?![\w.-])", "~", text)


def _slice(lines: list[str], line: int) -> str:
    first = max(1, line - PLAN_PACK_SLICE_LINES)
    return "\n".join(f"{n}\t{text}" for n, text in enumerate(lines[first - 1 : line + PLAN_PACK_SLICE_LINES], first))


def _file_pieces(repo: str, path: str, cited: list[int], ask: Ask) -> list[Piece]:
    """-> the outline of file PATH (its definitions with their lines) and the lines around each of the places CITED."""
    lines = read_text(os.path.join(repo, path)).splitlines()
    names = " ".join(f"{name}@{line}" for line, name in definitions(ask(repo, "nav", "outline", path).splitlines()))
    out = [Piece("Files the request names", path, f"- {path} ({len(lines)} lines): {names or 'no outline'}", Rank.TESTS)]
    return out + [
        Piece("Places the request cites", f"{path}:{line}", f"{path}:{line}\n```\n{_slice(lines, line)}\n```", Rank.CALLERS)
        for line in dict.fromkeys(cited)
        if line <= len(lines)
    ]


def _symbol_pieces(repo: str, goal: str, ask: Ask) -> list[Piece]:
    names = list(dict.fromkeys(SYMBOL_RE.findall(goal)))[:PLAN_PACK_SYMBOLS_MAX]
    found = {name: [row for row in ask(repo, "nav", "symbols", name).splitlines() if row.strip() and not row.startswith("#")] for name in names}
    return [Piece("Names the request gives", name, f"- `{name}`: {'; '.join(rows[:3])}", Rank.TESTS) for name, rows in found.items() if rows]


def build(cfg, repo: str, goal: str, entries: int, ask: Ask) -> str:
    """-> the pack for the request GOAL with ENTRIES backlog entries. REPO: the checkout its files are in; ASK answers the code lookups."""
    files = named_files(goal, [path for _, path in tracked_files(repo) or []])
    shown = list(files.items())[:PLAN_PACK_FILES_MAX]
    pieces = [
        Piece("Size and shape", "size", plan_shape.advice(cfg, entries, len(files))),
        Piece("Rules", "rules", check_rules()),
        Piece("Commands of this project", "commands", _project_facts(cfg)),
        *(piece for path, cited in shown for piece in _file_pieces(repo, path, cited, ask)),
        *_symbol_pieces(repo, goal, ask),
    ]
    return gate_hide.masked(_no_machine_paths(assemble(pieces, PLAN_PACK_MAX_CHARS), repo))


def write(a, goal: str, stage: str, ask: Ask = lp, clock: Callable[[], float] = time.monotonic) -> str:
    """Write the pack for GOAL into the work folder of STAGE. -> the sentence of the brief that names it; "" when it cannot be made: the plan runs without."""
    try:
        cfg = project(a.dir)
        off = bool(os.environ.get(ENV_NO_CONTEXT))  # no lookups: the rules and the facts need none
        until = Until(clock() + (0 if off else PLAN_PACK_LOOKUP_S), ask, clock)
        text = build(cfg, repo_dir(a.dir, cfg), goal, len(stage_entries(a.dir, a.feature)), until)
        folder = os.path.join(os.path.abspath(a.dir), WORK_DIR, stage)
        os.makedirs(folder, exist_ok=True)
        write_text(os.path.join(folder, PLAN_PACK_FILE), text)
        return PLAN_PACK_NOTE.format(feature=stage, file=PLAN_PACK_FILE)
    except Exception as ex:  # noqa: BLE001  # KEEP: the pack is a help; logged, the plan runs without it
        swallowed("plan_pack.write", ex)
        return ""
