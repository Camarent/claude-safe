"""Fallout of a change: the names and quoted texts it removed or renamed that other tracked files still use. Text search only, in the task's own job
worktrees; no language is parsed. A name counts when a deleted line declares it (USE_WORDS), the changed files no longer hold it and no other file
declares it; a quoted text of several words when, besides, no kept source file still writes it; a one-word text only when it left a set that lives on
(`"scan" | "courses"`). Docs, generated and third-party files are skipped, and files that another unmerged task of the stage edits."""

import os
import re
import subprocess
from collections.abc import Callable, Container, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import SimpleNamespace

from . import gitx, plan_files, worktree_base, worktree_marks
from .briefs_notes import is_docs_path
from .changed_select import has_test_name
from .configuration import AFFECTED_SKIP_DIRS, EV_SKIP, GIT_TIMEOUT_S, ORCH_LOG, REPO_PATH_SEP, WORK_DIR, work_branch
from .configuration.review_ready import (
    FALLOUT_MATES,
    FALLOUT_MAX_CHARS,
    FALLOUT_MAX_FILES,
    FALLOUT_MAX_LINE,
    FALLOUT_MIN_CHARS,
    STILL_USED_KEY,
    STILL_USED_REVIEW_NOTE,
    USE_WORDS,
)
from .generated import generated_among, marker
from .review_size import attributed
from .tasks import parse_tasks
from .util import read_jsonl, read_text
from .worktree_merge import predicted_match

NAME_RE = re.compile(r"[A-Za-z_$][\w$]*")
QUOTED_RE = re.compile(r"\"([^\"\n]+)\"|'([^'\n]+)'|`([^`\n]+)`")
VALUE_RE = re.compile(r"(?:\.(?=\w))?[\w/#@$][\w/#@$.:\-]*")  # a quoted text without blanks: a key, an event, a route; not prose, a query or a relative import
JOINED_RE = re.compile(r"[A-Za-z]\w*(?:[-_]\w+)+")  # a name of several words inside a quoted text: a class, a key, an event
COMPOUND_RE = re.compile(r"[a-z0-9][A-Z]|[A-Za-z0-9][_\-. /][A-Za-z0-9]")  # more than one word
BEFORE_RE = re.compile(r"[\w&<>\[\]][\w\s*&<>\[\]]*")  # what may stand between the start of a line and the name it declares
USE_RE = re.compile(r"(?P<path>[^\0]+)\0(?P<line>\d+)[\0:](?P<text>.*)", re.S)  # one line of `git grep -n -z`
ASSIGN_RE = re.compile(r"\s*(?:=(?!=)|:(?!:)|\([^()]*\)\s*\{\s*$)")  # `name =`, `name:`, `name() {`


@dataclass(frozen=True, slots=True)
class Use:
    path: str
    line: int
    text: str


@dataclass(frozen=True, slots=True)
class Tree:
    """One checkout of the job: its folder in the repo (REL, "" for the root), its path, and the commit the job started from."""

    rel: str
    path: str
    base: str

    def name(self, path: str) -> str:
        return f"{self.rel}/{path}" if self.rel else path


@dataclass(frozen=True, slots=True)
class Gone:
    """A name or quoted text the change removed: how to find a use of it, whether it is a text only, and for a one-word text the texts that stood on a line
    with it and are still there."""

    use: re.Pattern[str]
    text: bool = False
    mates: frozenset[str] | None = None


def _whole(name: str) -> re.Pattern[str]:
    edge = r"\w$\-" if "-" in name else r"\w$"
    return re.compile(rf"(?<![{edge}]){re.escape(name)}(?![{edge}])")


def _quoted(text: str) -> re.Pattern[str]:
    return re.compile(rf"([\"'`]){re.escape(text)}\1")


def declares(line: str, name: str) -> bool:
    """-> True when LINE introduces NAME: it starts with NAME and assigns it, or only plain words stand before NAME and none is a USE_WORDS word."""
    for m in _whole(name).finditer(line):
        before = line[: m.start()].strip()
        if not before:
            if ASSIGN_RE.match(line, m.end()):
                return True
        elif BEFORE_RE.fullmatch(before) and USE_WORDS.isdisjoint(before.split()):
            return True
    return False


def _sized(name: str) -> bool:
    return FALLOUT_MIN_CHARS <= len(name) <= FALLOUT_MAX_CHARS


def _declared_names(line: str) -> set[str]:
    return {n for n in NAME_RE.findall(line) if _sized(n) and COMPOUND_RE.search(n) and declares(line, n)}


def _joined_names(text: str) -> set[str]:
    """-> the names of several words in the quoted TEXT, `"chip quiz-question"`; none in prose with marks or in code."""
    return {n for n in JOINED_RE.findall(text) if _sized(n)} if all(map(VALUE_RE.fullmatch, text.split())) else set()


def _texts(line: str) -> set[str]:
    """-> the quoted texts of LINE."""
    return {next(filter(None, groups)) for groups in QUOTED_RE.findall(line)}


def _is_value(text: str) -> bool:
    """-> True when the quoted TEXT can stand for something other files name. A selector (`.tab-one`) does not: its name does."""
    return bool(_sized(text) and VALUE_RE.fullmatch(text) and re.search("[A-Za-z]", text)) and not JOINED_RE.fullmatch(text[1:])


def _gone_text(text: str, mates: Iterable[str], new_text: str) -> Gone | None:
    """-> how the quoted TEXT, deleted beside the texts MATES, is gone from NEW_TEXT; None when it is not."""
    if COMPOUND_RE.search(text):
        return None if _whole(text).search(new_text) else Gone(_quoted(text), text=True)
    alive = frozenset(m for m in mates if VALUE_RE.fullmatch(m) and _quoted(m).search(new_text))
    return Gone(_quoted(text), text=True, mates=alive) if alive and not _quoted(text).search(new_text) else None


def removed(deleted: Iterable[str], new_text: str) -> dict[str, Gone]:
    """-> {name or quoted text: Gone} for what the DELETED lines held and NEW_TEXT, the changed files as they are now, no longer holds. A one-word text also
    counts when NEW_TEXT holds the plain word, but not quoted. The shortest comes first."""
    names: set[str] = set()
    mates: dict[str, set[str]] = {}
    for line in deleted:
        names |= _declared_names(line)
        texts = _texts(line)
        for text in texts:
            mates.setdefault(text, set()).update(texts - {text})
    joined = set().union(*map(_joined_names, mates)) - names
    found = {name: Gone(_whole(name), text=name in joined) for name in names | joined if not _whole(name).search(new_text)}
    for text in {text for text in mates if _is_value(text)} - names - joined:
        if gone := _gone_text(text, mates[text], new_text):
            found[text] = gone
    return {name: found[name] for name in sorted(found, key=lambda n: (len(n), n))}


def _files(uses: Iterable[Use]) -> set[str]:
    return {use.path for use in uses}


def _still_there(name: str, gone: Gone, lines: Sequence[Use], uses: Sequence[Use]) -> bool:
    """-> True when the project still has NAME, so its USES are no leftovers: one of LINES declares it, or a source file still writes the text itself. A
    one-word text shares its word with anything: it is a leftover only when a use stands beside FALLOUT_MATES of its mates."""
    if gone.mates is not None:
        return not any(len(gone.mates & _texts(use.text)) >= FALLOUT_MATES for use in uses)
    if gone.text and any(_writes(use, name) for use in uses):
        return True
    return any(name in use.text and declares(use.text, name) for use in lines)


def _writes(use: Use, name: str) -> bool:
    return not (has_test_name(use.path) or is_docs_path(use.path)) and any(_whole(name).search(text) for text in _texts(use.text))


def leftovers(names: Mapping[str, Gone], lines: Sequence[Use], skipped: Container[str] = ()) -> dict[str, list[Use]]:
    """-> {name: its uses in LINES outside the files SKIPPED}, the name with the fewest files first. A name that is still there, or that too many files
    hold, is left out; a place is listed once, under the shortest name."""
    out: dict[str, list[Use]] = {}
    seen: set[Use] = set()
    for name, gone in names.items():
        uses = [use for use in lines if gone.use.search(use.text)]
        if len(_files(uses)) > FALLOUT_MAX_FILES or _still_there(name, gone, lines, uses):
            continue
        if fresh := [use for use in uses if use not in seen and use.path not in skipped]:
            out[name] = fresh
            seen.update(fresh)
    return dict(sorted(out.items(), key=lambda row: len(_files(row[1]))))


def _git(path: str, *args: str, ok: Sequence[int] = (0,), stdin_text: str | None = None) -> str:
    """-> stdout of a git call in PATH. RuntimeError when it fails or times out."""
    try:
        done = gitx.run(path, *args, timeout=GIT_TIMEOUT_S, stdin_text=stdin_text)
    except (OSError, subprocess.SubprocessError) as err:
        raise RuntimeError(f"git {args[0]} in {path}: {err}") from err
    if done.returncode not in ok:
        raise RuntimeError(f"git {args[0]} in {path}: {done.stderr.strip()[-200:]}")
    return done.stdout


def changed_files(tree: Tree) -> list[str]:
    """-> the files the job changes, adds or deletes in TREE, committed or not."""
    named = _git(tree.path, "diff", "--name-only", "--no-renames", "-z", tree.base) + _git(tree.path, "ls-files", "--others", "--exclude-standard", "-z")
    return [path for path in dict.fromkeys(named.split("\0")) if path]


def _deleted_lines(tree: Tree, paths: Sequence[str]) -> list[str]:
    if not paths:
        return []
    diff = _git(tree.path, "--literal-pathspecs", "diff", "-U0", "--no-ext-diff", "--no-color", "--no-renames", tree.base, "--", *paths)
    body = re.sub(r"(?m)^diff --git .*\n(?:(?!@@ |diff --git ).*\n)*", "", diff)  # the file headers hold `--- a/path` lines
    return [line[1:] for line in body.splitlines() if line.startswith("-")]


def _uses(tree: Tree, names: Iterable[str]) -> list[Use]:
    """-> the lines of TREE's tracked files that hold one of NAMES."""
    found = _git(tree.path, "grep", "-n", "-I", "-F", "-z", "--no-color", "-f", "-", ok=(0, 1), stdin_text="".join(f"{n}\n" for n in names))
    rows = (USE_RE.fullmatch(line) for line in found.split("\n"))
    return [Use(m["path"], int(m["line"]), m["text"]) for m in rows if m and len(m["text"]) <= FALLOUT_MAX_LINE]


def _gone(changed: Mapping[Tree, Sequence[str]]) -> dict[str, Gone]:
    """-> removed over the files CHANGED in each checkout. Docs and test files take no part in what was deleted: they name things, they do not make them;
    a docs line that still names a thing does not keep it."""
    deleted: list[str] = []
    now: list[str] = []
    for tree, paths in changed.items():
        deleted += _deleted_lines(tree, [p for p in paths if not (is_docs_path(p) or has_test_name(p))])
        now += [read_text(os.path.join(tree.path, p)) for p in paths if not is_docs_path(p)]
    return removed(deleted, "\n".join(now))


def find(trees: Sequence[Tree], skipped: Callable[[Tree, list[str]], set[str]]) -> dict[str, list[Use]]:
    """-> leftovers over the job checkouts TREES. SKIPPED(tree, paths) says which files of a checkout hold no use the dev could fix."""
    changed = {tree: changed_files(tree) for tree in trees}
    names = _gone(changed)
    if not names:
        return {}
    lines: list[Use] = []
    drop: set[str] = set()
    for tree in trees:
        uses = [use for use in _uses(tree, names) if use.path not in changed[tree]]
        drop |= {tree.name(path) for path in skipped(tree, sorted(_files(uses)))}
        lines += [Use(tree.name(use.path), use.line, use.text) for use in uses]
    return leftovers(names, lines, drop)


def _others_paths(a: SimpleNamespace, task: str) -> list[str]:
    """-> the Predicted paths of the other tasks of the stage whose work is not merged, started or not: the uses in them are theirs to change."""
    folder = os.path.join(a.dir, WORK_DIR, a.stage)
    skipped = [e.get("task") for e in read_jsonl(os.path.join(folder, ORCH_LOG)) if e.get("ev") == EV_SKIP]
    done = {task, *worktree_marks.recorded_merged(a.dir, a.stage), *skipped}
    others = [row["id"] for row in parse_tasks(plan_files.tasks_path(folder)) if row["id"] not in done]
    return [path for tid in others for path in plan_files.task_paths(folder, tid)]


def of_task(a: SimpleNamespace, task: str) -> dict[str, list[Use]]:
    """-> the leftovers of TASK of the stage A.stage in the project A.dir; {} when it has no job worktree. RuntimeError when git cannot answer."""
    if not worktree_base.live_job(a.dir, a.stage, task):
        return {}
    cfg, _, parts = worktree_marks.task_parts(a.dir, a.stage, task)
    want = work_branch(cfg, a.stage)
    trees = [Tree(rel, path, _git(path, "merge-base", worktree_base.base_branch(repo, want), "HEAD").strip()) for rel, repo, path in parts]
    others, rx = _others_paths(a, task), marker(a.dir)

    def skipped(tree: Tree, paths: list[str]) -> set[str]:
        by_name = {p for p in paths if is_docs_path(p) or not AFFECTED_SKIP_DIRS.isdisjoint(p.split(REPO_PATH_SEP)) or predicted_match(p, others, tree.rel)}
        rest = [p for p in paths if p not in by_name]
        return {*by_name, *generated_among(tree.path, rest, rx), *attributed(tree.path, rest)}

    return find(trees, skipped)


def problems(left: Mapping[str, Sequence[Use]], reasons: Mapping[str, object]) -> list[str]:
    """-> one message with the names of LEFT that have no entry in REASONS and where they are used, [] when each has one."""
    names = [name for name in left if not reasons.get(name)]
    if not names:
        return []
    rows = "; ".join(f"`{name}` in {_places(left[name])}" for name in names)
    return [f'the change removed these, still used in: {rows}. Fix each place, or give the reason it stays: `{STILL_USED_KEY}` {{"<name>": "<reason>"}}']


def _places(uses: Sequence[Use]) -> str:
    """-> `file:line` of the first use in each file."""
    first: dict[str, int] = {}
    for use in uses:
        first.setdefault(use.path, use.line)
    return ", ".join(f"{path}:{line}" for path, line in first.items())


def review_note(reasons: Mapping[str, object]) -> str:
    """-> the reviewer brief sentence with the names the dev left in other files and why, "" when there is none."""
    return STILL_USED_REVIEW_NOTE.format(rows="; ".join(f"`{name}`: {why}" for name, why in reasons.items())) if reasons else ""
