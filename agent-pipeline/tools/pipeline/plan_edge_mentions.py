"""Does source code mention a source file? The import test of the edge reasons (plan_edges): it reads no language, only the name of the file after a quote, a
dot, a slash or a colon. A name that many source files mention (`store`, `paths`) says nothing."""

import re
from collections.abc import Callable
from pathlib import Path, PurePath

from . import gitx
from .configuration import EDGE_COMMON_MIN_FILES, EDGE_COMMON_SHARE, EDGE_FOLDER_NAMED_STEMS, EDGE_FOLDER_NAMED_SUFFIXES, EDGE_NAME_MIN

_BEFORE = "[/.\"'`:]"


def import_name(path) -> str:
    """-> the name code uses for the source file PATH: its stem, or its folder for an index-style file; "" when it is too short to say something."""
    p = PurePath(path)
    name = p.parent.name if p.stem in EDGE_FOLDER_NAMED_STEMS or p.suffix in EDGE_FOLDER_NAMED_SUFFIXES else p.stem
    return name if len(name) >= EDGE_NAME_MIN else ""


class CodeMentions:
    """The mentions in the checkout REPO, whose git repos are REPOS. SOURCES are the source files of the plan: files with their extensions count as source
    files of the project, unless IS_FREE says they are tests or docs."""

    def __init__(self, repo, repos: Callable[[], list[str]], sources, is_free: Callable[[str], bool]):
        self.repo, self._repos, self._is_free = repo, repos, is_free
        self._globs = sorted({f"*{PurePath(p).suffix}" for p in sources if PurePath(p).suffix})
        self._texts: dict[str, str] = {}
        self._common: dict[str, bool] = {}
        self._total = -1

    def found(self, paths, files) -> bool:
        """True when one of the source files FILES mentions one of the source files PATHS by a name that is not common."""
        names = {name for p in paths if (name := import_name(p))}
        return any(re.search(rf"{_BEFORE}{re.escape(name)}(?![\w/-])", self._text(f)) and not self._is_common(name) for name in sorted(names) for f in files)

    def _text(self, path) -> str:
        """-> the text of PATH in the checkout, "" for a folder or a new file."""
        if path not in self._texts:
            file = Path(self.repo, path)
            self._texts[path] = file.read_text(encoding="utf-8", errors="replace") if file.is_file() else ""
        return self._texts[path]

    def _count(self, *command) -> int:
        """-> how many source files the git COMMAND lists."""
        return sum(not self._is_free(p) for r in self._repos() for p in gitx.try_text(r, *command, "--", *self._globs).splitlines())

    def _is_common(self, name) -> bool:
        if name not in self._common:
            if self._total < 0:
                self._total = self._count("ls-files")
            hits = self._count("grep", "-l", "-E", "-e", rf"{_BEFORE}{re.escape(name)}([^[:alnum:]_/-]|$)")
            self._common[name] = hits > max(EDGE_COMMON_MIN_FILES, EDGE_COMMON_SHARE * self._total)
        return self._common[name]
