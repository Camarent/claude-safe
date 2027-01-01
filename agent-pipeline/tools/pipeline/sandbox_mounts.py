"""sandbox_mounts: the mounts of one bubblewrap sandbox (agent_sandbox), one per place, as the options of its command."""

import os
from collections.abc import Iterable

from . import sandbox_git

RO, RW = "--ro-bind", "--bind"


class Mounts:
    """The mounts of one sandbox, one per place: a later one for the same place replaces the earlier one.
    A deeper place is mounted after the folder it is in."""

    def __init__(self) -> None:
        self._at: dict[str, list[str]] = {}

    def bind(self, kind, paths: Iterable[str]) -> None:
        """Show each of PATHS that exists at its own place, KIND is RO or RW; an empty text is no path."""
        for path in map(os.path.abspath, filter(None, paths)):
            if os.path.exists(path):
                self._at[path] = [kind, path, path]

    def discard(self, paths: Iterable[str]) -> None:
        """Show each folder of PATHS; what the session writes there is dropped."""
        for path in paths:
            if os.path.isdir(path):
                self._at[path] = ["--overlay-src", path, "--tmp-overlay", path]

    def layer(self, folder, upper, work) -> None:
        """Show FOLDER; what the session writes there lands in UPPER."""
        self._at[folder] = ["--overlay-src", folder, "--overlay", upper, work, folder]

    def file(self, source, place, kind=RO) -> None:
        """Show the file SOURCE at PLACE."""
        self._at[place] = [kind, source, place]

    def empty(self, place) -> None:
        self._at[place] = ["--tmpfs", place]

    def cover(self, files: Iterable[str]) -> None:
        """Show an empty device in the place of each of the host's FILES that a mount would show."""
        found = []
        for place, words in self._at.items():
            if words[0] == "--tmpfs":  # shows nothing of the host
                continue
            source = os.path.realpath(words[1])
            for path in filter(lambda p: sandbox_git.inside(p, source), map(os.path.realpath, files)):
                seen = os.path.normpath(os.path.join(place, os.path.relpath(path, source)))
                found += [seen] if self._mount_of(seen) == place else []
        for seen in found:
            self._at[seen] = [RO, os.devnull, seen]

    def _mount_of(self, path) -> str:
        """-> the place of the deepest mount PATH is in; "/" when none is."""
        while path not in self._at and path != os.path.dirname(path):
            path = os.path.dirname(path)
        return path

    def _shown(self, place) -> bool:
        """True when PLACE is read-only at its own path and so is the nearest mounted folder above it: one mount shows both.
        A second one would fail on a link."""
        folder = self._mount_of(os.path.dirname(place))
        return self._at[place] == [RO, place, place] and self._at.get(folder) == [RO, folder, folder]

    def argv(self) -> list[str]:
        places = sorted(self._at, key=lambda p: (p.rstrip(os.sep).count(os.sep), p))
        return [word for place in places if not self._shown(place) for word in self._at[place]]
