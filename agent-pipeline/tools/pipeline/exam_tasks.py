"""What the stage kept of the tasks that served a backlog entry: their texts, their own patches and the reports of their dev and reviewer.

A patch is the change of one task alone, saved at its merge (worktree_merge), so two entries that share a file keep their hunks apart. All of it is
text: no language is read."""

import fnmatch
import glob
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass

from search.leadparts import is_test

from . import worktree_base
from .configuration import EV_REPORT, ORCH_LOG, WEB_CHECK_SKIP_KEY, repo_dir
from .configuration.exam_batches import PATCHES_DIR
from .configuration.verdicts import DEV, REVIEWER
from .feature_entries import entries_of_text, feature_folder, feature_folders, folder_entries
from .task_text import task_ids
from .util import read_jsonl, read_text

_REPO_SEP = "__"
_FILE_RE = re.compile(r"(?m)^(?=diff --git )")
_HUNK_START_RE = re.compile(r"(?m)^(?=@@ )")
_PATH_RES = (
    r'(?m)^\+\+\+ ("b/.+"|b/.+?)\t?$',
    r'(?m)^--- ("a/.+"|a/.+?)\t?$',
    r"(?m)^rename to (.+)$",
    r'^diff --git .+ ("b/.+"|b/.+)',
)  # git puts a name with a quote, a backslash, a control character or, by default, a letter outside ASCII in quotes
_ESCAPE_RE = re.compile(rb'\\([0-7]{3}|[abtnvfr"\\])')
_ESCAPES = dict(zip(b'abtnvfr"\\', b'\a\b\t\n\v\f\r"\\', strict=True))


@dataclass(frozen=True, slots=True)
class Patch:
    """The hunks of one task in one file. REPO is the folder of its git repo below the workspace ("" for the workspace itself), PATH the file in it."""

    repo: str
    path: str
    text: str

    @property
    def name(self) -> str:
        """-> the file, named from the workspace."""
        return os.path.join(self.repo, self.path)

    def hunks(self) -> list[str]:
        """-> its hunks, each from its `@@` line on."""
        return _HUNK_START_RE.split(self.text)[1:]

    def lines(self) -> list[str]:
        """-> the added and removed lines, each with its sign."""
        body = self.text.partition("\n@@")[2]
        return [line for line in body.splitlines() if line.startswith(("+", "-"))]


@dataclass(frozen=True, slots=True)
class EntryTask:
    """One task of the feature: REF names it over all phases, DEV and REVIEW are the texts of its reports, oldest first, ENTRIES the ids it serves."""

    ref: str
    folder: str
    text: str
    patches: tuple[Patch, ...]
    dev: tuple[str, ...]
    review: tuple[str, ...]
    entries: frozenset[str] = frozenset()


def _repos(a, cfg) -> dict[str, str]:
    """-> {how a patch file names a repo: its folder below the workspace}."""
    top = os.path.abspath(a.dir)
    own = os.path.relpath(os.path.abspath(repo_dir(a.dir, cfg)), top)
    return {"": "", **{rel.replace("/", "_"): rel for rel in (*worktree_base.nested_repos(top), own) if rel != os.curdir}}


def files_in(diff: str) -> list[str]:
    """-> the files of DIFF, in order."""
    return [path for text in _FILE_RE.split(diff) if (path := _path_of(text))]


def unquoted(name: str) -> str:
    """-> the file name that git wrote as NAME, without its quotes and escapes."""
    quoted = re.fullmatch(r'"(.*)"', name)
    if not quoted:
        return name
    plain = _ESCAPE_RE.sub(lambda m: bytes([int(m[1], 8) & 0xFF if m[1].isdigit() else _ESCAPES[m[1][0]]]), quoted[1].encode())
    return plain.decode(errors="replace")


def _path_of(text: str) -> str:
    """-> the file the one-file diff TEXT is about; "" when it is none."""
    for form in _PATH_RES:
        if m := re.search(form, text):
            name = unquoted(m[1])
            return name if "rename" in form else name[2:]
    return ""


def _patches(folder: str, tid: str, repos: dict[str, str]) -> tuple[Patch, ...]:
    found = []
    for file in sorted(glob.glob(os.path.join(glob.escape(folder), PATCHES_DIR, f"{tid}*.patch"))):
        name, _, repo = os.path.basename(file).removesuffix(".patch").partition(_REPO_SEP)
        if name != tid:  # `task-10.patch` for task-1
            continue
        parts = ((_path_of(text), text) for text in _FILE_RE.split(read_text(file)))
        found += [Patch(repos.get(repo, repo), path, text.rstrip("\n") + "\n") for path, text in parts if path]
    return tuple(found)


def feature_tasks(a, cfg) -> list[EntryTask]:
    """-> the tasks in every phase of the feature of stage A, in order."""
    feature, repos, found = feature_folder(a.dir, a.stage), _repos(a, cfg), []
    entries = folder_entries(feature)
    for folder in feature_folders(feature):
        events = [e for e in read_jsonl(os.path.join(folder, ORCH_LOG)) if e.get("ev") == EV_REPORT]
        for tid in task_ids(folder):
            text = read_text(os.path.join(folder, f"{tid}.md"))
            said = {
                role: tuple(read_text(str(e.get("file") or "")) for e in events if e.get("task") == tid and e.get("role") == role) for role in (DEV, REVIEWER)
            }
            ref = tid if folder == feature else f"{os.path.basename(folder)}/{tid}"
            serves = frozenset(e.id for e in entries_of_text(entries, text))
            found.append(EntryTask(ref, folder, text, _patches(folder, tid, repos), said[DEV], said[REVIEWER], serves))
    return found


def task_patches(a, cfg, folder: str, tid: str) -> tuple[Patch, ...]:
    """-> the stored patches of task TID of the phase in FOLDER."""
    return _patches(folder, tid, _repos(a, cfg))


def is_document(cfg, name: str) -> bool:
    """-> True for a file the project counts as documentation."""
    return any(fnmatch.fnmatch(name, form) for form in cfg[WEB_CHECK_SKIP_KEY])


def code_patches(cfg, tasks: Iterable[EntryTask]) -> list[Patch]:
    """-> the patches of TASKS in files that are neither tests nor documents."""
    return [p for t in tasks for p in t.patches if not is_test(p.name) and not is_document(cfg, p.name)]
