"""The tests that use a changed code file, for the languages affected.py does not read: found by the imports of the files in the repo. A file whose users
are not found is handed back, so the caller can name it."""

import collections
import os
import re
from collections.abc import Callable
from typing import NamedTuple

from . import gitx
from .configuration import AFFECTED_SKIP_DIRS
from .configuration.languages import CODE_EXTS, CRATE_DEP_RE, GO_IMPORT_RE, INCLUDE_RE, JS_IMPORT_RE, OTHER_CODE_EXTS, Language
from .lang_tests import holds_tests, is_test_file, language_of
from .lang_units import crate_of, go_package, text_of

Uses = Callable[[str, list[str]], dict[str, set[str]]]  # (repo, its files of one language) -> {file: the files it uses}


class Users(NamedTuple):
    """The test files that use the changed code, the changed code files no test was found for, and the test files left out by a cap."""

    tests: list[str]
    unused: list[str]
    over: list[str]


def is_code(path: str) -> bool:
    """-> True when PATH is source code of a language that has tests."""
    return os.path.splitext(path)[1].lstrip(".") in (*CODE_EXTS, *OTHER_CODE_EXTS)


def foreign_code(paths: list[str]) -> list[str]:
    """-> the source files among PATHS that are not Python and no test files."""
    return [p for p in paths if is_code(p) and not p.endswith(".py") and not is_test_file(p)]


def _js_uses(root: str, files: list[str]) -> dict[str, set[str]]:
    """-> what each JavaScript or TypeScript file names by a relative path, with or without its extension; a folder stands for its index file."""
    known: dict[str, str] = {}
    for f in files:
        stem = os.path.splitext(f)[0]
        for name in (f, stem, os.path.dirname(f) if os.path.basename(stem) == "index" else f):
            known.setdefault(name, f)
    out = {}
    for f in files:
        named = [os.path.normpath(os.path.join(os.path.dirname(f), spec)) for spec in re.findall(JS_IMPORT_RE, text_of(root, f))]
        out[f] = {known.get(n) or known.get(os.path.splitext(n)[0], "") for n in named} - {""}  # `./a.js` may stand for a.ts
    return out


def _go_uses(root: str, files: list[str]) -> dict[str, set[str]]:
    """-> the files of the packages each Go file imports, and those of its own package."""
    packages = collections.defaultdict(set)
    for f in files:
        packages[go_package(root, f)].add(f)
    return {f: packages[go_package(root, f)].union(*(packages[p] for p in re.findall(GO_IMPORT_RE, text_of(root, f)) if p in packages)) for f in files}


def _rust_uses(root: str, files: list[str]) -> dict[str, set[str]]:
    """-> the files of the crate of each Rust file and of the crates it depends on by path: a crate is built as a whole."""
    crates = collections.defaultdict(set)
    for f in files:
        crates[crate_of(root, f)].add(f)
    needs = {
        crate: {os.path.normpath(os.path.join(crate or "", path)) for path in re.findall(CRATE_DEP_RE, text_of(root, os.path.join(crate or "", "Cargo.toml")))}
        for crate in crates
    }
    return {f: crates[crate].union(*(crates[c] for c in needs[crate] if c in crates)) for crate, own in list(crates.items()) for f in own}


def _cpp_uses(root: str, files: list[str]) -> dict[str, set[str]]:
    """-> the files whose name each C or C++ file includes, and the sources beside such a header with the same stem."""
    stems = collections.defaultdict(set)
    for f in files:
        stems[os.path.splitext(os.path.basename(f))[0]].add(f)
    out = {}
    for f in files:
        named = [os.path.splitext(os.path.basename(spec))[0] for spec in re.findall(INCLUDE_RE, text_of(root, f))]
        out[f] = {other for stem in named for other in stems.get(stem, ())}
    return out


USES: dict[str, Uses] = {"javascript": _js_uses, "go": _go_uses, "rust": _rust_uses, "cpp": _cpp_uses}


def _reached(uses: dict[str, set[str]], start: str) -> set[str]:
    """-> the files that use START, over any number of steps, START included."""
    users = collections.defaultdict(set)
    for f, used in uses.items():
        for other in used:
            users[other].add(f)
    seen, todo = {start}, [start]
    while todo:
        for f in users[todo.pop()] - seen:
            seen.add(f)
            todo.append(f)
    return seen


def _uses_of(root: str, lang: Language, tracked: list[str]) -> dict[str, set[str]]:
    """-> what each of the TRACKED files of LANG uses; {} for a language without a rule."""
    files = [f for f in tracked if language_of(f) is lang or (lang.name == "cpp" and _is_header(f))]
    return USES[lang.name](root, files) if lang.name in USES else {}


def users(root: str, paths: list[str]) -> Users:
    """-> the Users of the changed code files PATHS of ROOT; test files among PATHS are left out, and Python ones, which affected.py looks up."""
    tracked = [f for f in (gitx.try_out(root, "ls-files") or "").splitlines() if AFFECTED_SKIP_DIRS.isdisjoint(f.split("/"))]
    code = foreign_code(paths)
    langs = {lang for p in code if (lang := _code_language(p))}
    uses = {lang.name: _uses_of(root, lang, tracked) for lang in langs}
    everything = {f: used for found in uses.values() for f, used in found.items()}
    found = {p: {f for f in _reached(everything, p) if holds_tests(root, f)} for p in code}
    return Users(sorted(set().union(*found.values())), [p for p in code if not found[p]], [])


def _code_language(path: str) -> Language | None:
    """-> the language of the source file PATH; a C or C++ header is C++."""
    return language_of("x.cpp") if _is_header(path) else language_of(path)


def _is_header(path: str) -> bool:
    return path.endswith((".h", ".hpp", ".hxx"))
