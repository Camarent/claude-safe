"""Which folders below a search root are another checkout of the same repo (a linked worktree or a clone). The symbol, text and index walks never
enter one: its files are copies of files the walk already sees. Decided by what git records, never by a folder name."""

import os
from collections.abc import Callable, Iterator
from pathlib import Path

from pipeline import gitx


def _git_dirs(top) -> tuple[str, bool] | None:
    """(common git dir, is a linked worktree) of the checkout at TOP; None when TOP is no checkout. Reads files only, starts no process."""
    dot = os.path.join(top, ".git")
    if os.path.isdir(dot):
        return os.path.realpath(dot), False
    try:
        git_dir = os.path.join(top, Path(dot).read_text(encoding="utf-8").removeprefix("gitdir:").strip())
    except (OSError, UnicodeDecodeError):  # no .git entry, or not one git wrote: TOP is no checkout
        return None
    try:
        common = Path(git_dir, "commondir").read_text(encoding="utf-8").strip()
    except OSError:  # a submodule: its git dir is its own common dir
        return os.path.realpath(git_dir), False
    return os.path.realpath(os.path.join(git_dir, common)), True


def _enclosing_checkout(path) -> str | None:
    """The nearest folder at or above PATH that is a checkout, else None."""
    cur = os.path.abspath(path)
    while _git_dirs(cur) is None:
        up = os.path.dirname(cur)
        if up == cur:
            return None
        cur = up
    return cur


def _shares_history(top, nested) -> bool:
    """True when the first commits of NESTED (for a shallow clone, its oldest ones) exist in the checkout TOP: a clone of the same repo."""
    first = (gitx.try_text(nested, "rev-list", "--max-parents=0", "HEAD")).split()
    return any((r := gitx.try_run(top, "cat-file", "-e", c)) is not None and r.returncode == 0 for c in first)


def other_checkout_test(root) -> Callable[[str], bool]:
    """-> test(folder): True when FOLDER, below ROOT, is another checkout of a repo the walk of ROOT already covers.
    A submodule or an unrelated nested repo is not one."""
    root = os.path.realpath(root)
    top = _enclosing_checkout(root)
    found_top = _git_dirs(top) if top else None
    own = found_top[0] if found_top else None

    def is_other(folder) -> bool:
        found = _git_dirs(folder)
        if found is None:
            return False
        common, linked = found
        if common == own:
            return True
        if linked:  # its main checkout lies below ROOT too, so that one is walked
            return os.path.basename(common) == ".git" and common.startswith(root + os.sep)
        return top is not None and _shares_history(top, folder)

    return is_other


def walk(root, keep_dir) -> Iterator[tuple[str, list[str], list[str]]]:
    """os.walk of ROOT without the folders whose name KEEP_DIR(name) refuses and without other checkouts of the same repo."""
    is_other = other_checkout_test(root)
    for d, ds, ns in os.walk(root):
        ds[:] = [x for x in ds if keep_dir(x) and not is_other(os.path.join(d, x))]
        yield d, ds, ns


def nested(root, keep_dir) -> list[str]:
    """The other checkouts below ROOT, relative to it (for a tool that does its own walk)."""
    is_other, out = other_checkout_test(root), []
    for d, ds, _ in os.walk(root):
        ds[:] = [x for x in ds if keep_dir(x)]
        hit = {x for x in ds if is_other(os.path.join(d, x))}
        out += [os.path.relpath(os.path.join(d, x), root) for x in hit]
        ds[:] = [x for x in ds if x not in hit]
    return sorted(out)
