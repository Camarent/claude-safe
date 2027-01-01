#!/usr/bin/env python3
"""The pack of a backlog entry: all a script knows about it in one file, so that its examiner reads no whole files and no diff of the stage.

    python3 -I exam_pack.py --dir D --stage S L7 [L8 ...]     write audits/exam-pack-<entry>.md of each entry and the record audits/exam-packs.json

Prints `VERDICT: DONE` with one line per entry. No model call. A part that cannot be made (no patch, no code index) is missing from the pack; the
session then reads the branch itself."""

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import IntEnum

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir; the imports below need the tools dir
from search.lpcall import lp

from pipeline import exam_code, excused, fix_limit, gitx, plan_criteria
from pipeline.audit_format import audit_base, stage_work_branch
from pipeline.claim_map import merged
from pipeline.configuration import DONE, VERDICT_PREFIX, WORK_DIR, project, repo_dir
from pipeline.configuration.entry_flow import EXAMINER_STEP_PREFIX
from pipeline.configuration.exam_batches import (
    EXAM_LEFT_OUT_NAMES,
    EXAM_LOOKUP_ENTRY_S,
    EXAM_LOOKUP_S,
    EXAM_MUTATION_LINE_MAX,
    EXAM_MUTATION_PATTERN,
    EXAM_PACK_FILE,
    EXAM_PACK_MAX_CHARS,
    EXAM_PACKS_FILE,
    TRIAGE_CLASS,
    TRIAGE_FACTS,
)
from pipeline.exam_code import Ask, Function, Span, Until
from pipeline.exam_tasks import EntryTask, Patch, code_patches, feature_tasks, is_document, is_test
from pipeline.exam_triage import triage
from pipeline.examiner import entry_part
from pipeline.feature_entries import feature_folder
from pipeline.task_text import done_block
from pipeline.util import read_text, work_path, write_text


class Rank(IntEnum):
    """What a capped pack keeps first. A session can open a function by itself; that a test or a caller changed or exists, it has to be told."""

    FIRST = 0  # the entry, its criteria, its reports and its own hunks
    CALLERS = 1  # a few lines per call, so they leave room for the tests
    TESTS = 2
    FUNCTIONS = 3
    DOCUMENTS = 4


@dataclass(frozen=True, slots=True)
class Piece:
    """One part of a pack: the section it stands in, its name for the list of what was left out, its text, its rank, and the smaller pieces that may stand for
    it when it does not fit."""

    section: str
    name: str
    text: str
    rank: Rank = Rank.FIRST
    parts: tuple["Piece", ...] = ()


def pack_path(a, entry: str) -> str:
    """-> the pack file of ENTRY."""
    return work_path(os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage), EXAM_PACK_FILE.format(entry=entry), create=True)


def read_packs(stage_dir: str) -> dict:
    """-> the record of the packs of STAGE_DIR: {entry: {"head": commit, "chars", "files", "functions", "triage"}}; {} when there is none."""
    return json.loads(read_text(work_path(stage_dir, EXAM_PACKS_FILE)) or '{"entries": {}}')["entries"]


def _taken(pieces: Sequence[Piece], limit: int) -> tuple[list[Piece], list[Piece]]:
    """-> (the PIECES that fit into LIMIT characters, those that do not), chosen by rank. Of one that is too big its parts are tried."""
    size, kept, left, seen = 0, [], [], set[str]()
    queue = sorted(pieces, key=lambda piece: piece.rank)
    while queue:
        piece = queue.pop(0)
        need = len(piece.text.strip("\n")) + 1 + (0 if piece.section in seen else len(piece.section) + len("\n## \n"))
        if size + need <= limit:
            size += need
            seen.add(piece.section)
            kept.append(piece)
        elif piece.parts:
            queue[:0] = piece.parts
        else:
            left.append(piece)
    return kept, left


def assemble(pieces: Sequence[Piece], limit: int = EXAM_PACK_MAX_CHARS) -> str:
    """-> the text of PIECES in their order, each section under its heading, in at most LIMIT characters beside the last section, which names the pieces that
    did not fit. A hunk goes in whole or not at all: half of one misleads."""
    order = [part for piece in pieces for part in (piece, *piece.parts)]
    kept, left = _taken(pieces, limit)
    out, section = [], ""
    for piece in sorted(kept, key=lambda piece: next(i for i, other in enumerate(order) if other is piece)):
        out.append((f"\n## {piece.section}\n" if piece.section != section else "") + piece.text.strip("\n") + "\n")
        section = piece.section
    if left:
        names = [f"{piece.name} ({len(piece.text)} characters)" for piece in left]
        more = f", and {len(names) - EXAM_LEFT_OUT_NAMES} more" if len(names) > EXAM_LEFT_OUT_NAMES else ""
        told = ", ".join(names[:EXAM_LEFT_OUT_NAMES]) + more
        out.append(f"\n## Left out\nA pack holds {limit} characters. Look at these yourself when a scenario needs them: {told}\n")
    return "".join(out).lstrip("\n")


def _fenced(text: str, language: str = "") -> str:
    return f"```{language}\n{text.strip(chr(10))}\n```\n"


def _proof(task: EntryTask) -> str:
    """-> the tests the reports of TASK name per done criterion, and what they say about mutation checks."""
    claims = {**merged(task.dev), **merged(task.review)}
    rows = [f"- {task.ref} {label}: {answer if isinstance(answer, str) else ', '.join(answer)}" for label, answer in claims.items()]
    for role, texts in (("dev", task.dev), ("reviewer", task.review)):
        said = [line.strip() for line in (texts[-1] if texts else "").splitlines() if re.search(EXAM_MUTATION_PATTERN, line, re.I) and not line.startswith("{")]
        rows += [f"- {task.ref}, {role}: {line[:EXAM_MUTATION_LINE_MAX]}" for line in said]
    return "\n".join(rows)


def _facts(feature: str, entry: str, tasks: Iterable[EntryTask]) -> list[Piece]:
    """-> what earlier steps recorded about ENTRY: reworded criteria, excused behaviour, limits without a test on the data of their finding."""
    limits = [
        f"- {t.ref}: {p}" for t in tasks for p in fix_limit.stage_problems(t.folder) if os.path.basename(t.ref) in p.split()[1:2]
    ]  # a problem line is `fix-limit: <task> ...`
    found = (
        ("reworded criteria", plan_criteria.facts(feature, entry)),
        ("excused behaviour", excused.facts(feature, entry)),
        ("limits", "These tasks add a limit and try it on no data of the finding:\n" + "\n".join(limits) if limits else ""),
    )
    return [Piece("What earlier steps saw", name, text) for name, text in found if text]


def _spans(a, cfg) -> dict[str, Span]:
    """-> {repo folder below the workspace: the commits of the stage there} of each repo whose checkout is at the head of the stage branch."""
    top, main = os.path.abspath(a.dir), os.path.abspath(repo_dir(a.dir, cfg))
    rel = os.path.relpath(main, top)
    here, head = (gitx.try_text(main, "rev-parse", "--verify", "-q", ref).strip() for ref in ("HEAD", stage_work_branch(a, cfg)))
    return {"" if rel == os.curdir else rel: Span(main, audit_base(a, cfg), stage_work_branch(a, cfg))} if head and here == head else {}


def _other_hunks(others: Sequence[EntryTask], name: str) -> dict[str, list[str]]:
    """-> {task and its entries: its hunks in file NAME} of those of OTHERS that changed it."""
    found = {f"{t.ref} ({', '.join(sorted(t.entries)) or 'no entry'})": [h for p in t.patches if p.name == name for h in p.hunks()] for t in others}
    return {task: hunks for task, hunks in found.items() if hunks}


def _looked_up(spans: dict[str, Span], patches: Sequence[Patch], others: Sequence[EntryTask], ask: Until) -> tuple[list[Function], dict[str, str]]:
    """-> (the changed functions of the files of PATCHES, {file: its diff with wide context} for each file `lp` knows nothing about). A file
    whose lookup came too late has neither: the hunks of its tasks are in the pack. OTHERS: the tasks that do not serve the entry."""
    found: list[Function] = []
    wide: dict[str, str] = {}
    for name in dict.fromkeys(p.name for p in patches):
        mine = [p for p in patches if p.name == name]
        span = spans.get(mine[0].repo)
        if span is None or not os.path.isfile(os.path.join(span.root, mine[0].path)):
            continue
        theirs = _other_hunks(others, name)
        known = exam_code.functions(span, mine[0].path, [h for p in mine for h in p.hunks()], theirs, ask)
        if known is None and not ask.over() and (text := exam_code.wide_diff(span, mine[0].path)):
            wide[name] = text
        found += known or []
    return found, wide


def _hunks(section: str, task: EntryTask, patch: Patch, rank: Rank) -> Piece:
    """-> the piece of PATCH of TASK, whose hunks may stand alone when all of them do not fit."""
    hunks = patch.hunks()
    parts = [Piece(section, f"{patch.name} of {task.ref}, hunk {n}", f"{task.ref}, {patch.name}:\n{_fenced(h, 'diff')}", rank) for n, h in enumerate(hunks, 1)]
    return Piece(section, f"{patch.name} of {task.ref}", f"{task.ref}:\n{_fenced(patch.text, 'diff')}", rank, tuple(parts) if len(parts) > 1 else ())


def _function(f: Function) -> Piece:
    also = f"Also changed by {', '.join(f.also)}: this is the text with all changes.\n" if f.also else ""
    return Piece("Changed functions as the branch has them now", f"{f.name} {f.place}", f"{f.place}\n{also}{_fenced(f.text)}", Rank.FUNCTIONS)


def _code(cfg, patches: Sequence[tuple[EntryTask, Patch]], found: list[Function], wide: dict[str, str]) -> list[Piece]:
    """-> the pieces on the code of an entry: its PATCHES, the changed functions FOUND, and the WIDE diffs in place of the hunks of their files. Documents go
    last, unless the entry changed nothing else."""
    only_text = all(is_document(cfg, p.name) for _, p in patches)
    ranks = {p.name: Rank.DOCUMENTS if is_document(cfg, p.name) and not only_text else Rank.FIRST for _, p in patches}
    hunks = [_hunks("Changes of its tasks", t, p, ranks[p.name]) for t, p in patches if p.name not in wide]
    whole = [
        Piece("Changes in files without a code index, over the whole stage (another entry may have a part in them)", name, _fenced(text, "diff"))
        for name, text in wide.items()
    ]
    calls = [Piece("Who calls them", f"callers of {f.name}", f"{f.name} ({f.place}):\n{_fenced(f.callers)}", Rank.CALLERS) for f in found if f.callers]
    return [*hunks, *whole, *(_function(f) for f in found if f.text), *calls]


def _told(feature: str, entry: str, tasks: Sequence[EntryTask]) -> list[Piece]:
    """-> the pieces on ENTRY from texts: the Done lines of its TASKS, what earlier steps recorded, and what the reports name as proof."""
    return [
        *(Piece("What its tasks had to make true", f"Done lines of {t.ref}", f"- {t.ref}: {' '.join(' '.join(done_block(t.text)).split())}") for t in tasks),
        *_facts(feature, entry, tasks),
        *(Piece("Tests and mutation checks its reports name", f"proof of {t.ref}", text) for t in tasks if (text := _proof(t))),
    ]


def build(a, cfg, entry: str, known: Sequence[EntryTask], spans: dict[str, Span], ask: Until) -> tuple[str, dict]:
    """-> (the pack of ENTRY, its row of the record without the commit). KNOWN: the tasks of the feature. ASK answers the code lookups."""
    tasks, others, feature = [t for t in known if entry in t.entries], [t for t in known if entry not in t.entries], feature_folder(a.dir, a.stage)
    patches = [(t, p) for t in tasks for p in t.patches]
    code = code_patches(cfg, tasks)
    changes = [(t, p) for t, p in patches if p in code or is_document(cfg, p.name)]
    found, wide = _looked_up(spans, code, others, ask)
    pieces = [
        Piece("The entry", "the entry", entry_part(a, EXAMINER_STEP_PREFIX + entry)),
        *_told(feature, entry, tasks),
        *_code(cfg, changes, found, wide),
        *(_hunks("Tests added or changed", t, p, Rank.TESTS) for t, p in patches if is_test(p.name)),
    ]
    text = assemble(pieces)
    row = triage(cfg, tasks, bool(plan_criteria.facts(feature, entry)), bool(excused.facts(feature, entry)))
    return text, {"chars": len(text), "files": sorted({p.name for _, p in patches}), "functions": sorted({f.name for f in found}), "triage": row}


def write_packs(a, cfg, entries: Sequence[str], ask: Ask = lp, clock: Callable[[], float] = time.monotonic) -> dict:
    """Write the pack of each of ENTRIES and the record. Each entry has its share of the time for lookups: a big one leaves the later ones theirs.
    -> the record."""
    end = clock() + EXAM_LOOKUP_S
    spans, stage_dir = _spans(a, cfg), os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage)
    known, tasks, head = read_packs(stage_dir), feature_tasks(a, cfg), branch_head(a, cfg)
    for n, entry in enumerate(entries):
        now = clock()
        share = min(EXAM_LOOKUP_ENTRY_S, (end - now) / (len(entries) - n))
        text, row = build(a, cfg, entry, tasks, spans, Until(now + share, ask, clock))
        write_text(pack_path(a, entry), text)
        known[entry] = {"head": head, **row}
    write_text(work_path(stage_dir, EXAM_PACKS_FILE, create=True), json.dumps({"entries": known}, indent=2, ensure_ascii=False) + "\n")
    return known


def branch_head(a, cfg) -> str:
    """-> the commit of the stage branch; "" when git knows none."""
    return gitx.try_text(os.path.abspath(repo_dir(a.dir, cfg)), "rev-parse", "--verify", "-q", stage_work_branch(a, cfg)).strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The packs the examiners read.")
    parser.add_argument("--dir", default=".")
    parser.add_argument("--stage", required=True)
    parser.add_argument("entries", nargs="+")
    a = parser.parse_args(argv)
    a.dir = os.path.abspath(a.dir)
    record = write_packs(a, project(a.dir), a.entries)
    rows = [(entry, record[entry]) for entry in a.entries]
    lines = [
        f"{entry}: {row['chars']} characters, {row['triage'][TRIAGE_CLASS]} ({', '.join(row['triage'][TRIAGE_FACTS]) or 'no fact'})" for entry, row in rows
    ]
    print("\n".join([VERDICT_PREFIX + DONE, *lines]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
