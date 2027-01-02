"""How much code the first audit round of a stage has to judge: its tasks and its changed lines, over every repo that holds the stage branch.

Documents count apart, generated files count as code, and what cannot be counted is named, never taken for nothing: the caller then asks for more audit."""

import fnmatch
import glob
import os
import re
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import NamedTuple

from . import gitx, worktree_base
from .audit_batch import counted_tasks, task_folder, task_key
from .audit_format import stage_range, stage_work_branch
from .configuration import AUDIT_DOCUMENTS_KEY, INSTRUCTION_FILES_KEY
from .configuration.exam_batches import PATCHES_DIR
from .configuration.gitbranch import release_branch
from .exam_tasks import Patch, task_patches, unquoted
from .util import read_text
from .worktree_merge import PATCH_CAP

_GITLINK = "160000"  # the mode of a commit of another repo in `git diff --raw`
_RENAMED_FROM_RE = re.compile(r"(?m)^rename from (.+)$")
_ONE_FILE_RE = re.compile(r"(?m)^diff --git ")
_LINK_RE = re.compile(rf"(?m)^(index \S+|new file mode|deleted file mode) {_GITLINK}$")


class Range(NamedTuple):
    """The commits of the stage in the git repo at PATH, whose folder below the workspace is REL ("" for the workspace). BASE or HEAD is "" when unknown."""

    rel: str
    path: str
    base: str
    head: str

    @property
    def spec(self) -> str:
        return f"{self.base}...{self.head}"


@dataclass(slots=True)
class Size:
    """TASKS and LINES without documents, DOC_TASKS and DOC_LINES of documents. UNKNOWN names what could not be counted. STEERS: a document that is an
    instruction file changed; it counts as code. RANGES are the repos that were read. PLANNED are the keys of the tasks that were
    counted. GONE: there is nothing to measure, as after a merge: git cannot read the range of the audited repo, or no range holds a change."""

    tasks: int = 0
    doc_tasks: int = 0
    lines: int | None = None
    doc_lines: int | None = None
    unknown: list[str] = field(default_factory=list)
    steers: bool = False
    ranges: list[Range] = field(default_factory=list)
    planned: tuple[str, ...] = ()
    gone: bool = False


def _named_document(cfg, name: str) -> bool:
    return any(fnmatch.fnmatch(name, form) for form in cfg[AUDIT_DOCUMENTS_KEY])


def _instruction(cfg, name: str) -> bool:
    """-> True when NAME, a path from the workspace, is one the project lists as instructions. An entry without a `/` is the name of a file or a folder at any
    depth; any other is a path from the root, of a file or a folder. In both `*` stands for any characters."""
    for entry in cfg[INSTRUCTION_FILES_KEY]:
        form = entry.removeprefix("./")
        if "/" not in entry and any(fnmatch.fnmatch(part, form) for part in name.split("/")):
            return True
        at_root = form.removeprefix("**/")  # "at any depth" holds for the root too
        if any(fnmatch.fnmatch(name, path) or fnmatch.fnmatch(name, path.rstrip("/") + "/*") for path in (form, at_root)):
            return True
    return False


def is_audit_document(cfg, name: str) -> bool:
    """-> True for a file the arch and sec audits need not judge: a document that gives no instructions to an agent or a tool."""
    return _named_document(cfg, name) and not _instruction(cfg, name)


class Kept(NamedTuple):
    """The stored PATCHES of a task. WHOLE: they are all of its change, none was cut and each names its file."""

    patches: tuple[Patch, ...]
    whole: bool


def _kept(a, cfg, task: dict) -> Kept:
    folder, tid = task_folder(a, task), str(task.get("id", ""))
    stored = [f for end in ("", "__*") for f in glob.glob(os.path.join(glob.escape(folder), PATCHES_DIR, f"{glob.escape(tid)}{end}.patch"))]
    patches = task_patches(a, cfg, folder, tid)
    files = sum(len(_ONE_FILE_RE.findall(read_text(file))) for file in stored)
    return Kept(patches, files == len(patches) and all(os.path.getsize(file) < PATCH_CAP for file in stored))


def _only_documents(cfg, kept: Kept) -> bool:
    """-> True when every file in the stored patches KEPT of a task is a document. A task without a patch, or with one that is not whole, counts as code: its
    predicted paths are a plan, and nothing ties a commit to it that could confirm them."""
    olds = {os.path.join(p.repo, unquoted(old)) for p in kept.patches for old in _RENAMED_FROM_RE.findall(p.text.partition("\n@@")[0])}
    names = {p.name for p in kept.patches} | olds
    return bool(names) and kept.whole and all(is_audit_document(cfg, name) for name in names)


def _repos_with_code(cfg, kept: list[Kept]) -> set[str]:
    """-> the repos in which the stored patches KEPT change lines of code."""
    return {p.repo for k in kept for p in k.patches if p.lines() and not _LINK_RE.search(p.text) and not is_audit_document(cfg, p.name)}


def _sha(repo: str, ref: str) -> str:
    return gitx.try_text(repo, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}").strip()


def _ranges(a, cfg, audit_dir: str) -> list[Range]:
    """-> the range of the audited repo, and of every other repo of the workspace that holds the stage branch: there from its release branch on, because a
    phase records its start for the audited repo only."""
    top, audited = os.path.abspath(a.dir), os.path.abspath(audit_dir)
    own, found = stage_range(a, cfg, audit_dir), []
    for rel in ("", *worktree_base.nested_repos(top)):
        path = os.path.join(top, rel) if rel else top
        if path == audited:
            continue
        if (rel or os.path.exists(os.path.join(top, ".git"))) and (head := _sha(path, f"refs/heads/{stage_work_branch(a, cfg)}")):
            found.append(Range(rel, path, _sha(path, release_branch(path, cfg)), head))
    rel = os.path.relpath(audited, top)
    return [Range("" if rel == os.curdir else rel, audited, own.base, own.head), *found]


def _diff(rng: Range, *args: str) -> list[str] | None:
    """-> the NUL-separated fields of `git diff ARGS` over RNG; None when git fails."""
    done = gitx.try_run(rng.path, "diff", "--ignore-submodules=none", "-z", *args, rng.spec)
    return done.stdout.split("\0") if done is not None and done.returncode == 0 else None


def _rows(fields: list[str]) -> list[tuple[tuple[str, ...], int | None]]:
    """-> (the path, for a renamed file the old and the new one; its added plus deleted lines, None for a file without a text diff) per row of --numstat."""
    rows: list[tuple[tuple[str, ...], int | None]] = []
    left = iter(fields)
    for row in left:
        if not row:
            continue
        added, deleted, path = row.split("\t", 2)
        names = (path,) if path else (next(left), next(left))
        rows.append((names, int(added) + int(deleted) if added.isdigit() and deleted.isdigit() else None))
    return rows


def _links(fields: list[str]) -> list[str]:
    """-> the paths in the fields of `--raw --no-renames` where the commit of another repo changed."""
    return [path for row, path in zip(fields[::2], fields[1::2], strict=False) if _GITLINK in row.lstrip(":").split(" ")[:2]]


def _read(rng: Range) -> tuple[list[str], list[str]] | None:
    """-> the fields of --numstat and of --raw over RNG; None when one end is unknown or git fails."""
    if not rng.base or not rng.head:
        return None
    numbers, raw = _diff(rng, "-M", "--numstat"), _diff(rng, "--raw", "--no-renames")
    return None if numbers is None or raw is None else (numbers, raw)


def _add(size: Size, cfg, rng: Range, known: set[str]) -> bool | None:
    """Adds the changed lines of RNG to SIZE. KNOWN are the repos that are counted on their own, by their folder. -> whether RNG holds a change; None when git
    cannot read it."""
    if not (got := _read(rng)):
        size.unknown.append(f"git cannot read the range of {rng.rel or 'the repo'}")
        return None
    numbers, raw = got
    size.lines, size.doc_lines = size.lines or 0, size.doc_lines or 0
    links = {os.path.join(rng.rel, path) for path in _links(raw)}
    size.unknown += [f"{name} is a repo without the stage branch" for name in sorted(links - known)]
    rows = [([os.path.join(rng.rel, path) for path in paths], count) for paths, count in _rows(numbers)]
    size.steers = size.steers or any(_named_document(cfg, name) and _instruction(cfg, name) for names, _ in rows for name in names)
    _add_rows(size, cfg, [(names, count) for names, count in rows if names[-1] not in links])
    return bool(rows)


def _add_rows(size: Size, cfg, rows: list[tuple[list[str], int | None]]) -> None:
    """Adds ROWS, the names and the changed lines of each file, to the lines of SIZE. A code file without a text diff has lines nobody can count."""
    blind = []
    for names, count in rows:
        if all(is_audit_document(cfg, name) for name in names):
            size.doc_lines = (size.doc_lines or 0) + (count or 0)
        elif count is None:
            blind.append(names[-1])
        else:
            size.lines = (size.lines or 0) + count
    if blind:
        size.unknown.append(f"{len(blind)} files without lines to count, the first is {blind[0]}")


def size_of(a, cfg, tasks: list[dict], audit_dir: str, before: Collection[str] | None = None) -> Size:
    """-> the size of stage A with TASKS, whose audits read AUDIT_DIR. Code in the stored patches of a repo where the ranges show none contradicts the count.
    BEFORE: the keys of the tasks the last measure counted."""
    counted = counted_tasks(a, tasks, before)
    kept = [_kept(a, cfg, t) for t in counted]
    docs = sum(_only_documents(cfg, k) for k in kept)
    size = Size(len(kept) - docs, docs, ranges=_ranges(a, cfg, audit_dir), planned=tuple(sorted({task_key(a, t) for t in counted})))
    known, silent = {rng.rel for rng in size.ranges}, _repos_with_code(cfg, kept)
    changed = []
    for rng in size.ranges:
        so_far = size.lines or 0, len(size.unknown)
        changed.append(_add(size, cfg, rng, known))
        if (size.lines or 0, len(size.unknown)) != so_far:
            silent.discard(rng.rel)
    size.gone = changed[0] is None or not any(changed)
    size.unknown += [f"tasks changed code in {rel or 'the repo'}, its range shows none" for rel in sorted(silent)]
    return size
