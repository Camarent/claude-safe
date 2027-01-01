"""sandbox_git: the git folder a sandboxed agent session works on, and what comes back from it.

The session never sees the real git folder. Private stands in its place: its own refs, index, settings and objects, with the real objects as a
read-only alternate. After the session exactly one thing is taken over per checkout: the new commits of the branch it was given (take_over).
Everything else the session did to its git folder is thrown away with it.

- checkouts(worktree, roots): the checkouts of the session, from the records of git and the driver. A `.git` file in the worktree is only
  believed when the git folder it names has the matching record.
- Strays: the `.git` entries of the worktree that are none of its checkouts. One the session made or replaced is removed when it ends.
"""

import contextlib
import fcntl
import json
import os
import re
import shutil
import stat
import subprocess
from collections.abc import Generator, Iterable
from dataclasses import dataclass

from . import gitx, worktree_base
from .configuration import GIT_LONG_TIMEOUT_S, WT_DIR
from .configuration.sandbox import (
    RUNNING_MARK,
    SANDBOX_GIT_COPIED,
    SANDBOX_GIT_REF_MAX_BYTES,
    SANDBOX_GITDIR_COPIED,
    SANDBOX_OBJECTS_DIR,
    SESSION_MARK,
)

DOT_GIT = ".git"
WORKTREES = "worktrees"
SHA_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class SandboxError(RuntimeError):
    """The session left something the pipeline does not take over: its run counts as failed."""


@dataclass(frozen=True, slots=True)
class Checkout:
    """One checkout of the session: its folder, its git folder, the common git folder, its branch (full ref, "" for a detached HEAD) and the commit there."""

    path: str
    own: str
    common: str
    ref: str
    tip: str

    @property
    def linked(self) -> bool:
        return self.own != self.common


def inside(path, folder) -> bool:
    """True when PATH is FOLDER or below it, as spelled."""
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def _text(path) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def _dirs(path) -> tuple[str, str] | None:
    """-> (git folder, common git folder) of the checkout PATH, None when its `.git` names no folder that records PATH as its worktree."""
    dot = os.path.join(path, DOT_GIT)
    if os.path.isdir(dot) and not os.path.islink(dot):
        return dot, dot
    named = _text(dot).removeprefix(worktree_base.GITFILE_PREFIX).strip()
    own = os.path.normpath(os.path.join(path, named))
    folder, common = os.path.dirname(own), os.path.dirname(os.path.dirname(own))
    if not named or os.path.basename(folder) != WORKTREES or inside(common, path):
        return None
    back = os.path.join(own, _text(os.path.join(own, "gitdir")))
    return (own, common) if os.path.realpath(os.path.dirname(back)) == os.path.realpath(path) else None


def _checkout(path) -> Checkout:
    dirs = _dirs(path)
    if dirs is None:
        raise SandboxError(f"{path}/{DOT_GIT} is not the git folder of this checkout")
    ref = gitx.try_text(path, "symbolic-ref", "-q", "HEAD").strip()
    if ref != gitx.try_text(path, "symbolic-ref", "-q", "--no-recurse", "HEAD").strip():
        raise SandboxError(f"the branch of {path} is a link to {ref}")
    return Checkout(path, *dirs, ref, gitx.try_text(path, "rev-parse", "--verify", "-q", "HEAD").strip())


def _recorded_nested(worktree, roots) -> list[str]:
    """-> the nested checkouts the driver made in the job worktree WORKTREE, from the stage manifests of ROOTS."""
    found: list[str] = []
    for root in roots:
        folder = os.path.join(root, WT_DIR)
        for stage in os.listdir(folder) if os.path.isdir(folder) else []:
            for job in worktree_base.read_manifest(root, stage).values():
                paths = [os.path.abspath(p) for p in worktree_base.job_worktrees(job).values()]
                found += paths if worktree in paths else []
    return sorted({p for p in found if p != worktree and inside(p, worktree)})


def common_of(worktree) -> str:
    """-> the common git folder of WORKTREE, "" when it is no checkout."""
    dirs = _dirs(worktree)
    return dirs[1] if dirs else ""


def checkouts(worktree, roots) -> list[Checkout]:
    """-> the checkout at WORKTREE and the nested ones the driver recorded; [] when WORKTREE is no git checkout."""
    if not os.path.lexists(os.path.join(worktree, DOT_GIT)):
        return []
    return [_checkout(path) for path in (worktree, *_recorded_nested(worktree, roots))]


def _alternates(objects) -> list[str]:
    """-> the object folders the object folder OBJECTS borrows from, and theirs."""
    found: list[str] = []
    for line in _text(os.path.join(objects, "info", "alternates")).splitlines():
        folder = os.path.normpath(os.path.join(objects, line))
        if line and not line.startswith("#") and folder not in found:
            found += [folder, *_alternates(folder)]
    return found


def _write(path, text) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _copy(names, source, target) -> None:
    for name in names:
        if os.path.isfile(os.path.join(source, name)):
            os.makedirs(os.path.dirname(os.path.join(target, name)), exist_ok=True)
            shutil.copyfile(os.path.join(source, name), os.path.join(target, name))


class Private:
    """The stand-in for the common git folder of CHECKOUTS (they share it), built in FOLDER. NUMBER tells the stand-ins of one session apart."""

    def __init__(self, folder, number, checkouts_of_it) -> None:
        self.checkouts: list[Checkout] = checkouts_of_it
        self.common = self.checkouts[0].common
        self.folder = os.path.join(folder, f"git{number}")
        self.objects = os.path.join(self.folder, "objects")
        self.shown = [(o, os.path.join(SANDBOX_OBJECTS_DIR, f"{number}-{i}")) for i, o in enumerate(self._real_objects())]
        self._build()

    def _real_objects(self) -> list[str]:
        real = os.path.join(self.common, "objects")
        return [real, *_alternates(real)]

    def _build(self) -> None:
        _copy(SANDBOX_GIT_COPIED, self.common, self.folder)
        # the refs below are plain files, whatever store the real folder uses
        gitx.try_run(self.common, "config", "--file", os.path.join(self.folder, "config"), "--unset", "extensions.refstorage")
        _write(os.path.join(self.objects, "info", "alternates"), "".join(f"{place}\n" for _, place in self.shown))
        refs = gitx.out(self.common, "for-each-ref", "--sort=refname", "--format=%(objectname) %(refname)")
        _write(os.path.join(self.folder, "packed-refs"), refs + "\n" if refs else "")
        os.makedirs(os.path.join(self.folder, "refs", "heads"))
        for c in self.checkouts:
            own = os.path.join(self.folder, os.path.relpath(c.own, self.common))
            _copy(SANDBOX_GITDIR_COPIED, c.own, own)
            if c.linked:
                _write(os.path.join(own, "commondir"), "../..\n")
                _write(os.path.join(own, "gitdir"), f"{c.path}/{DOT_GIT}\n")
                _write(self.git_file(c), f"{worktree_base.GITFILE_PREFIX} {c.own}\n")

    def git_file(self, checkout) -> str:
        """-> the file shown as the `.git` of the linked worktree CHECKOUT."""
        return f"{self.folder}-file-{self.checkouts.index(checkout)}"

    def _tip(self, ref) -> str:
        """-> the commit the session left on REF, "" when it is gone. Read as text: a link or another ref in its place is refused, git would follow it."""
        path = self.folder
        for part in ref.split("/"):
            path = os.path.join(path, part)
            if os.path.islink(path):
                raise SandboxError(f"the session put a link in the place of {ref}")
        if os.path.lexists(path):
            tip = self._small(path)
            if not SHA_RE.fullmatch(tip):
                raise SandboxError(f"the session left no commit name in {ref}")
            return tip
        packed = os.path.join(self.folder, "packed-refs")
        rows = [line.split(" ", 1) for line in ("" if os.path.islink(packed) else self._small(packed)).splitlines()]
        return next((row[0] for row in rows if row[1:] == [ref] and SHA_RE.fullmatch(row[0])), "")

    @staticmethod
    def _small(path) -> str:
        if not os.path.isfile(path) or os.path.getsize(path) > SANDBOX_GIT_REF_MAX_BYTES:
            raise SandboxError(f"the session left no plain file at {os.path.basename(path)}")
        return _text(path)

    def _check_objects(self) -> None:
        """Only folders and plain files may be read as objects; the borrowing the session may have written is dropped."""
        if os.path.islink(self.objects):
            raise SandboxError("the session replaced its object folder")
        remove(os.path.join(self.objects, "info"))
        for folder, dirs, files in os.walk(self.objects):
            for path in (os.path.join(folder, name) for name in (*dirs, *files)):
                if os.path.islink(path) or not (os.path.isdir(path) or os.path.isfile(path)):
                    raise SandboxError("the session put a link among its git objects")

    def take_over(self) -> None:
        """Bring the new commits of each checkout to its branch in the real git folder. Raises SandboxError when a branch holds
        anything but new commits on top of the old one."""
        moved = [(c, tip) for c in self.checkouts if c.ref and (tip := self._tip(c.ref)) and tip != c.tip]
        if moved:
            self._check_objects()
        for checkout, tip in moved:
            self._import(checkout, tip)

    def _import(self, c, tip) -> None:
        """git packs the objects of the session, checks and names each one itself on the way into the real folder; the commit is then judged there alone."""
        borrowed = os.pathsep.join(real for real, _ in self.shown)
        env = {**os.environ, "GIT_OBJECT_DIRECTORY": self.objects, "GIT_ALTERNATE_OBJECT_DIRECTORIES": borrowed, "GIT_NO_REPLACE_OBJECTS": "1"}
        pack = f"{self.folder}.pack"
        wanted = f"{tip}\n" + (f"^{c.tip}\n" if c.tip else "")
        with open(pack, "wb") as f:
            made = gitx.run_files(self.common, "pack-objects", "--revs", "--stdout", "-q", given=wanted.encode(), stdout=f, env=env)
        if made.returncode:
            raise SandboxError(f"the commits of the session cannot be read: {made.stderr.decode(errors='replace')[-200:]}")
        with open(pack, "rb") as f:
            taken = gitx.run_files(self.common, "index-pack", "--stdin", "--strict", stdin=f, stdout=subprocess.DEVNULL)
        if taken.returncode:
            raise SandboxError(f"the commits of the session are damaged: {taken.stderr.decode(errors='replace')[-200:]}")
        self._judge(c, tip)
        if gitx.run(self.common, "update-ref", "--no-deref", "-m", "sandboxed session", c.ref, tip, c.tip or "0" * len(tip)).returncode:
            raise SandboxError(f"{c.ref} changed while the session ran: its commit {tip} was not taken over")
        gitx.out(c.path, "reset", "-q", timeout=GIT_LONG_TIMEOUT_S)  # the index follows the branch; no file changes

    def _judge(self, c, tip) -> None:
        if gitx.try_text(self.common, "cat-file", "-t", tip).strip() != "commit":
            raise SandboxError(f"{tip} on {c.ref} is no commit")
        if c.tip and gitx.run(self.common, "merge-base", "--is-ancestor", c.tip, tip).returncode:
            raise SandboxError(f"{tip} does not build on {c.tip}: the session rewrote {c.ref}")
        if gitx.run(self.common, "rev-list", "--objects", "--quiet", tip, *([f"^{c.tip}"] if c.tip else []), timeout=GIT_LONG_TIMEOUT_S).returncode:
            raise SandboxError(f"objects of {tip} are missing")


def privates(folder, found) -> list[Private]:
    """-> one stand-in per common git folder of the checkouts FOUND."""
    commons = list(dict.fromkeys(c.common for c in found))
    return [Private(folder, n, [c for c in found if c.common == common]) for n, common in enumerate(commons)]


@contextlib.contextmanager
def marked(found, writable, name, kept=()) -> Generator[None]:
    """Record in the git folder of each checkout of FOUND that a session works there: gitx then runs no monitor program and accepts no bare repo in the tree.
    In a linked worktree the mark stays and names the folders the session could write: gitx then runs no hook from them. In the main checkout, where the
    hooks are read-only for the session, it goes when the session has ended; NAME tells the marks of sessions at the same time apart.
    While the session runs, each checkout also has a running mark with KEPT (see keep). This process holds a lock on it, so gitx knows the mark of a
    driver that was killed. The mark goes when the session ends, also when it raised."""
    own = [os.path.join(c.own, f"{SESSION_MARK}-{name}") for c in found if not c.linked]
    running = [os.path.join(c.own, f"{RUNNING_MARK}-{name}") for c in found]
    with contextlib.ExitStack() as held:
        for path in own:
            held.callback(remove, path)
            _write(path, "")
        for path in running:
            held.enter_context(_held_mark(path, json.dumps(kept)))
        for c in found:
            if c.linked:
                path = os.path.join(c.own, SESSION_MARK)
                _write(path, "".join(f"{folder}\n" for folder in sorted({*_text(path).splitlines(), *writable})))
        yield


@contextlib.contextmanager
def _held_mark(path, text) -> Generator[None]:
    """The file PATH with TEXT, locked until the context ends, then removed. It gets its name only when it is locked: nobody sees it without its lock."""
    place = os.path.join(os.path.dirname(path), f"new-{os.path.basename(path)}")
    with open(place, "w", encoding="utf-8") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.write(text)
            f.flush()
            os.rename(place, path)
            yield
        finally:
            remove(place)
            remove(path)


def keep(entries, folders=()) -> list[tuple[str, list[int] | None]]:
    """-> what a running mark says the session cannot have planted: the `.git` ENTRIES there are now, each with its identity (the session may put another
    one in its place), and the FOLDERS that are read-only for it, whatever is in them."""
    return [*((p, gitx.entry_identity(p)) for p in entries if not gitx.is_planted(p)), *((p, None) for p in folders)]


def submodule_places(checkout) -> tuple[list[str], list[str]]:
    """-> (the folders of the submodules of the checkout folder CHECKOUT that hold no `.git`, the folders that must stay in their place: those around a
    submodule, and a submodule with a `.git`). A session that could write the first, or move the second away, could plant a `.git` where git looks for
    the submodule and runs the programs its settings name. Raises SandboxError when a folder on the way is a link or a file: a mount there would show
    another place."""
    try:
        folders = gitx.submodules(checkout)
    except subprocess.SubprocessError as error:
        raise SandboxError(f"the submodules of {checkout} cannot be listed: {error}") from error
    empty, pinned = [], []
    for folder in folders:
        place = checkout
        for part in os.path.relpath(folder, checkout).split(os.sep):
            place = os.path.join(place, part)
            if os.path.islink(place) or os.path.isfile(place):
                raise SandboxError(f"{place} is on the way to a submodule and is no folder")
            pinned.append(place)
        if not os.path.lexists(os.path.join(place, DOT_GIT)):
            empty.append(pinned.pop())
    return empty, sorted(set(pinned))


def remove(path) -> None:
    """Remove PATH, whatever it is; a link goes, not what it names."""
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


class Strays:
    """The `.git` entries in WORKTREE that belong to none of the checkouts FOUND: (device, inode) of each before the session."""

    def __init__(self, worktree, found: Iterable[Checkout], read_only=(), bare=False) -> None:
        """READ_ONLY: the folders the session cannot change; they are not searched. BARE: also find git folders with another name, by their `HEAD`."""
        self.worktree = worktree
        self.checkouts = list(found)
        self._own = {os.path.join(c.path, DOT_GIT) for c in self.checkouts}
        self._skipped, self._bare = set(read_only), bare
        self.before, closed = self._scan()
        if closed:
            raise SandboxError(f"{closed[0]} cannot be searched for git folders")

    def _scan(self) -> tuple[dict[str, tuple[int, int]], list[str]]:
        """-> ({`.git` entry: its identity}, the folders that cannot be read)."""
        found, closed = {}, []

        def failed(error) -> None:
            if not isinstance(error, FileNotFoundError):  # one that is gone meanwhile holds nothing
                closed.append(error.filename)

        for folder, dirs, files in os.walk(self.worktree, onerror=failed):
            if folder in self._skipped:
                dirs[:] = []
                continue
            names = [DOT_GIT] if DOT_GIT in (*dirs, *files) else []
            if self._bare and "HEAD" in files and ("commondir" in files or {"objects", "refs"} <= set(dirs)):
                names.append("HEAD")
            for dot in (os.path.join(folder, name) for name in names):
                if dot not in self._own:
                    try:
                        info = os.lstat(dot)
                        found[dot] = (info.st_dev, info.st_ino)
                    except OSError as error:
                        failed(error)
            dirs[:] = [d for d in dirs if d != DOT_GIT]
        return found, closed

    def _opened(self) -> tuple[dict[str, tuple[int, int]], list[str]]:
        """-> ({`.git` entry: its identity}, the folders the session had closed): each one is opened first, so nothing hides in it."""
        opened: list[str] = []
        while True:
            found, closed = self._scan()
            if not closed:
                return found, opened
            if set(closed) <= set(opened):
                raise SandboxError(f"{closed[0]} cannot be searched for git folders")
            for path in closed:
                for folder in (os.path.dirname(path), path):
                    if os.path.isdir(folder) and not os.path.islink(folder):
                        os.chmod(folder, stat.S_IRWXU)
            opened += closed

    def clear(self) -> None:
        """Remove each entry the session made, and put back the `.git` file of a nested checkout it moved away. An entry from before was read-only: it
        is the same one, also when the session moved the folder around it. Raises SandboxError when the session closed a folder to this search."""
        known = set(self.before.values())
        found, opened = self._opened()
        for dot, identity in found.items():
            if identity not in known:
                remove(dot)
        for c in self.checkouts:
            if c.linked and _dirs(c.path) != (c.own, c.common):
                place = self.worktree
                for part in os.path.relpath(c.path, self.worktree).split(os.sep):
                    place = os.path.join(place, part)
                    if os.path.islink(place) or os.path.isfile(place):
                        os.remove(place)
                os.makedirs(c.path, exist_ok=True)
                remove(os.path.join(c.path, DOT_GIT))
                _write(os.path.join(c.path, DOT_GIT), f"{worktree_base.GITFILE_PREFIX} {c.own}\n")
        if opened:
            raise SandboxError(f"the session closed the folder {opened[0]}")
