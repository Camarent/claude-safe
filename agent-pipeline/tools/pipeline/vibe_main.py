"""vibe_main: what a sandboxed Vibe session may change in the main checkout.

- commits(agent, checkout): whether the brief of the agent has it commit there. Any other session reads the checkout and cannot change it.
- hook_guard(worktree, common): for a session that may write the checkout, the files the project's hooks are made of. They are read-only inside, so the
  hooks can stay on outside.
"""

import contextlib
import os
from collections.abc import Generator, Iterable
from dataclasses import dataclass, field

from . import gitx
from .configuration import project
from .configuration.vibe_sandbox import SANDBOX_COMMIT_AGENTS, SANDBOX_HOOK_WRAPPERS, SANDBOX_IN_PLACE_AGENTS, SANDBOX_LINKS_MAX
from .vibe_git_box import SandboxError, inside, remove


def commits(agent, checkout) -> bool:
    """True when a session of AGENT in the main checkout CHECKOUT commits there by its brief: the docs writer, and a dev of a project without job worktrees."""
    return agent in SANDBOX_COMMIT_AGENTS or (agent in SANDBOX_IN_PLACE_AGENTS and not project(checkout).get("worktrees"))


@dataclass(slots=True)
class HookGuard:
    """The places in WORKTREE the project's hooks are read from: READ_ONLY (files and folders), PINNED (the folders above them, which must not be moved
    away) and LINKS (link: what it names) on the way to them."""

    worktree: str
    read_only: list[str] = field(default_factory=list)
    pinned: list[str] = field(default_factory=list)
    links: dict[str, str] = field(default_factory=dict)

    def add(self, path) -> str:
        """Guard PATH and every link on the way to it -> the place it leads to. A place outside the worktree is out of the reach of the session."""
        for _ in range(SANDBOX_LINKS_MAX):
            if not inside(path, self.worktree):
                return path
            place, parts = self.worktree, os.path.relpath(path, self.worktree).split(os.sep)
            for n, part in enumerate(parts):
                place = os.path.join(place, part)
                if os.path.islink(place):
                    self.links[place] = os.readlink(place)
                    path = os.path.normpath(os.path.join(os.path.dirname(place), self.links[place], *parts[n + 1 :]))
                    break
                if n < len(parts) - 1:
                    self.pinned.append(place)
            else:
                if path == self.worktree:
                    raise SandboxError("the hooks folder is the checkout itself")
                self.read_only.append(path)
                return path
        raise SandboxError(f"too many links on the way to the hooks: {path}")

    def check(self) -> None:
        """Put back each link the session changed. Raises SandboxError when there was one."""
        changed = [link for link, to in self.links.items() if not os.path.islink(link) or os.readlink(link) != to]
        for link in changed:
            remove(link)
            os.symlink(self.links[link], link)
        if changed:
            raise SandboxError(f"the session changed {changed[0]}, which leads to the hooks of the project")


def hook_guard(worktree, common) -> HookGuard:
    """-> the guard of the hooks git runs in the checkout WORKTREE with the git folder COMMON: of `core.hooksPath`, else of the default folder."""
    guard = HookGuard(worktree)
    named = gitx.try_text(worktree, "config", "--type=path", "--get", "core.hooksPath").rstrip("\n")
    folder = os.path.normpath(os.path.join(worktree, named)) if named else os.path.join(common, "hooks")
    real = os.path.realpath(worktree)
    if inside(folder, real):  # the setting may spell the checkout without the links on the way to it
        folder = os.path.normpath(os.path.join(worktree, os.path.relpath(folder, real)))
    if not inside(folder, common):
        folder = guard.add(folder)
        if os.path.basename(folder) in SANDBOX_HOOK_WRAPPERS:
            folder = guard.add(os.path.dirname(folder))
    for entry in os.scandir(folder) if os.path.isdir(folder) else ():
        if entry.is_symlink():
            guard.add(os.path.normpath(os.path.join(folder, os.readlink(entry.path))))
    return guard


def shut(folders, guard) -> list[str]:
    """-> FOLDERS and what GUARD keeps read-only. A link cannot be mounted on."""
    return [p for p in (*folders, *guard.read_only) if not os.path.islink(p)]


@contextlib.contextmanager
def present(folders: Iterable[str]) -> Generator[None]:
    """Each missing folder of FOLDERS is there, empty, for the time of the session: one that is missing could be made by the session.
    Something else may put files there meanwhile; then it stays."""
    made = []
    for folder in folders:
        if os.path.lexists(folder):
            continue
        above = folder
        while not os.path.lexists(above):
            made.append(above)
            above = os.path.dirname(above)
        os.makedirs(folder)
    try:
        yield
    finally:
        for folder in sorted(made, key=len, reverse=True):
            with contextlib.suppress(OSError):
                os.rmdir(folder)
