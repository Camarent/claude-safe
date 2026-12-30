"""The phases the lead skipped, for the acceptance step: a checklist command that needs a file only a skipped phase would have made
is not run, and the reviewer of the MANUAL items is told which phases are out of scope. The Plan.md checklist itself stays as written."""

import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from . import gitx, lang_tests, task_text, worktree_base
from .configuration import ACCEPTANCE_CMD_TAG, BASE_FILE, EV_REPORT, EV_SKIP, ORCH_LOG, PHASES_DIR, SCRIPT, SUCCESS_VERDICTS, WORK_DIR
from .configuration.languages import SCRIPT_RUNNERS
from .plan_files import paths_in
from .steps_history import history
from .util import read_jsonl, read_text

ACCEPTANCE_SKIPPED = "SKIPPED"  # acceptance.md status of a `cmd:` line that needs a file of a skipped phase (not run)


# `python3 -I tools/ptest.py`, `node scripts/run.mjs`: the program that runs the named files, group 1
SCRIPT_RUN_RE = re.compile(rf"\b(?:{'|'.join(SCRIPT_RUNNERS)})[\d.]*\s+(?:-\S+\s+)*(\S+\.\w+)")


class SkippedPhase(NamedTuple):
    """A phase whose every task ends in a skip and left no work behind: its folder name, the note of the last skip, and the Predicted paths of its tasks."""

    name: str
    note: str
    paths: frozenset[str]


def skip_note(evs: list[dict], tid: str) -> str | None:
    """-> the note of task TID's skip when a skip is its newest event ("" for a skip with no note), else None."""
    mine = history(evs, tid)
    return str(mine[-1].get("note") or "") if mine and mine[-1]["ev"] == EV_SKIP else None


def reported_done(evs: list[dict], tids: list[str]) -> bool:
    """True when a session finished one of the tasks TIDS or a reviewer passed it: the skip then accepts that work as it is."""
    return any(e["ev"] == EV_REPORT and e.get("task") in tids and e.get("role") != SCRIPT and e.get("verdict") in SUCCESS_VERDICTS for e in evs)


def committed(folder: Path, repo: str, branch: str, evs: list[dict], tids: list[str], paths: frozenset[str], release: str = "") -> bool:
    """True when BRANCH of REPO may hold work of the phase FOLDER: a commit made after the phase start (BASE_FILE) and up to its last skip changes one of PATHS.
    A folder without a BASE_FILE (a plain stage) starts at the ref RELEASE.
    The lead commits the work of a stuck task by hand, then skips it. Later commits belong to other phases. True too when git cannot tell."""
    if not paths:
        return False
    if any(p.startswith(rel.rstrip("/") + "/") for rel in worktree_base.nested_repos(repo) for p in paths):
        return True  # a nested repo has its own history, not read here
    base = read_text(str(folder / BASE_FILE)).strip() or release
    out = gitx.try_out(repo, "log", "--format=%ct", f"{base}..{branch}", "--", *sorted(paths)) if base else None
    if out is None:
        return True
    last = max(e.get("t", float("inf")) for e in evs if e["ev"] == EV_SKIP and e.get("task") in tids)
    return any(int(t) <= last for t in out.split())


def skipped_phases(workspace: str, feature: str, repo: str, branch: str) -> list[SkippedPhase]:
    """-> the phases of FEATURE that have tasks, whose every task was skipped, and that left no work on BRANCH of REPO, in folder order.
    A skip that accepts finished work puts nothing out of scope (reported_done, committed)."""
    found = []
    for folder in sorted(Path(workspace, WORK_DIR, feature, PHASES_DIR).glob("*/")):
        tids = task_text.task_ids(str(folder))
        evs = read_jsonl(str(folder / ORCH_LOG))
        notes = [skip_note(evs, tid) for tid in tids]
        if tids and all(n is not None for n in notes):
            paths = frozenset(p for tid in tids for p in paths_in(read_text(str(folder / f"{tid}.md"))))
            if not reported_done(evs, tids) and not committed(folder, repo, branch, evs, tids, paths):
                found.append(SkippedPhase(folder.name, notes[-1] or "", paths))
    return found


def nothing_made(workspace: str, feature: str, folder_name: str, repo: str, branch: str) -> str | None:
    """-> the note of the last skip when every task of the phase FOLDER_NAME was skipped and left no work ("" for a skip with no note), else None.
    Such a phase has nothing its done_when could check."""
    return next((ph.note for ph in skipped_phases(workspace, feature, repo, branch) if ph.name == folder_name), None)


def _names(word: str, path: str) -> bool:
    """True when WORD of a command names the file PATH: its path, the end of that path (`test_x.py`, `tests/test_x.py`), or a longer path that ends with it."""
    return word == path or path.endswith("/" + word) or word.endswith("/" + path)


def _program(cmd: str) -> str:
    """-> the script that the command CMD runs, "" when it runs none; a test file is what the command checks, not its program."""
    m = SCRIPT_RUN_RE.search(cmd)
    return m[1].removeprefix("./") if m and not lang_tests.is_test_file(m[1].removeprefix("./")) else ""


def _in_tree(word: str, root: str) -> bool:
    """True when WORD names something below ROOT: the path itself, or the end of the path of a file (a test runner finds `test_x.py` by its name)."""
    return os.path.exists(os.path.join(root, word)) or any(p.as_posix().endswith("/" + word) for p in Path(root).rglob(os.path.basename(word) or word))


def _words(cmd: str) -> list[str]:
    """-> the words of the command CMD that can name a file, without a leading `./`."""
    return [w for x in re.findall(r"[\w./-]+", cmd) if (w := x.removeprefix("./"))]


def _missing_for(cmd: str, phases: list[SkippedPhase], root: str) -> tuple[str, str] | None:
    """-> (phase name, path) of the first file that CMD names, a phase of PHASES would have made, and ROOT lacks; None when CMD needs no such file.
    None too when CMD also names a file of the same kind that ROOT has: that part of the command is a real check, so the command runs.
    The program itself (_program) is no such file. A package or target that a test command names (lang_tests.units_named) counts as its folder or file."""
    units = lang_tests.units_named(cmd)
    words = [*units, *_words(cmd)]
    named = [(ph.name, p, w) for ph in phases for p in sorted(ph.paths) for w in words if _names(w, p) or (w in units and p.startswith(w + "/"))]
    gap = next(((name, p) for name, p, w in named if not _in_tree(w, root)), None)
    if gap is None:
        return None
    kind, program = os.path.splitext(gap[1])[1], _program(cmd)
    return None if any((w in units or os.path.splitext(w)[1] == kind) and w != program and _in_tree(w, root) for w in words) else gap


def split_items(items: list[tuple[str, str]], phases: list[SkippedPhase], root: str) -> tuple[list[tuple[str, str]], list[str]]:
    """-> (the checklist ITEMS to run in ROOT, one SKIPPED line per command left out because a phase of PHASES never made the file it names)."""
    kept, lines = [], []
    for tag, text in items:
        gap = _missing_for(text, phases, root) if tag == ACCEPTANCE_CMD_TAG else None
        if gap is None:
            kept.append((tag, text))
        else:
            lines.append(f"- {ACCEPTANCE_SKIPPED}: `{text}`: {gap[1]} belongs to phase {gap[0]}, whose tasks were all skipped")
    return kept, lines


def in_scope(reviewer: Callable[[str], str] | None, phases: list[SkippedPhase]) -> Callable[[str], str] | None:
    """-> REVIEWER with the scope note of PHASES in front of every brief; REVIEWER itself when there is none or no phase was skipped."""
    note = scope_note(phases)
    if reviewer is None or not note:
        return reviewer
    ask = reviewer
    return lambda brief: ask(note + brief)


def scope_note(phases: list[SkippedPhase]) -> str:
    """-> the reviewer brief text that puts the work of PHASES out of scope; "" when no phase was skipped."""
    if not phases:
        return ""
    named = "; ".join(f"{ph.name} ({ph.note or 'no reason given'})" for ph in phases)
    return (
        f"The lead skipped every task of these phases: {named}. Their work is out of scope: judge each item without it, "
        "and give no FAIL for work only they would have done.\n"
    )
