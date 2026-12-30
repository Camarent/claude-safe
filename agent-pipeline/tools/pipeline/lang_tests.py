"""The test files and the test commands of any language, read from the table configuration.languages: is a file a test, which language does a command test,
how is one changed test file run. A file or command the table does not cover is handed back, so the caller can name it as not run."""

import functools
import glob
import itertools
import json
import os
import re
import shlex
import subprocess

from .configuration import (
    AFFECTED_NOT_TEST_PATHS,
    AFFECTED_SKIP_FILE,
    AFFECTED_TEST_NAME_RE,
    MARKER_NODE_SEP,
    REPO_PATH_SEP,
    SHELL_COMMAND_FLAG_RE,
    SHELL_RUNNER_WORDS,
)
from .configuration.languages import (
    BUILD_WORDS,
    CARGO_UNIT,
    CTEST_UNIT,
    FILE_UNIT,
    GO_UNIT,
    LANGUAGES,
    OTHER_CODE_EXTS,
    PACKAGE_MANAGERS,
    PACKAGE_OPTS,
    RUST_FEATURE_RE,
    STALE_BUILD,
    TEST_DIRS,
    Language,
)
from .configuration.planning_testcmd import SHELL_SYNTAX_RE
from .lang_units import crate_of, features_off, go_ignored, target_off, text_of, units_of
from .util import strip_qrun_prefix

FILES_FIELD = "{files}"  # the place of the test files in a command setting such as `affected_test_cmd`
RUNNER_WORD_GAP = 3  # most words between `go` and `test`: options such as `cargo +nightly --locked test`


def words_of(line: str) -> list[str]:
    """-> the argv of the command LINE; [] when its quoting does not parse."""
    try:
        return shlex.split(line)
    except ValueError:
        return []


def _ext(path: str) -> str:
    return os.path.splitext(path.split(MARKER_NODE_SEP)[0])[1].lstrip(".")


def language_of(path: str) -> Language | None:
    """-> the language of the file PATH (a pytest node id is cut off), None when the table has none for its extension."""
    return next((lang for lang in LANGUAGES if _ext(path) in lang.exts), None)


def is_test_file(path: str) -> bool:
    """-> True when the repo path PATH is a test file: by its name in any language (AFFECTED_TEST_NAME_RE), or by a path rule of its language."""
    name = os.path.basename(path)
    if path in AFFECTED_NOT_TEST_PATHS or name == AFFECTED_SKIP_FILE:
        return False
    lang = language_of(path)
    return bool(re.fullmatch(AFFECTED_TEST_NAME_RE, name) or (lang and lang.paths and re.fullmatch(lang.paths, path)))


def holds_inline_test(root: str, path: str) -> bool:
    """-> True when the source file PATH under ROOT holds a test of its own, as its language allows."""
    lang = language_of(path)
    return bool(lang and lang.inline and re.search(lang.inline, text_of(root, path)))


def is_helper(root: str, path: str) -> bool:
    """-> True when PATH counts as a test file only by its folder (`__tests__`) and holds no test."""
    lang = language_of(path)
    by_name = re.fullmatch(AFFECTED_TEST_NAME_RE, os.path.basename(path))
    return bool(lang and lang.body and not by_name and is_test_file(path) and not re.search(lang.body, text_of(root, path)))


def holds_tests(root: str, path: str) -> bool:
    """-> True when the file PATH of ROOT holds tests a runner can run: a test file that is no helper, or a source file with tests of its own."""
    return (is_test_file(path) and not is_helper(root, path)) or holds_inline_test(root, path)


def maybe_test(path: str) -> bool:
    """-> True for a code file in a test folder that no rule reads as a test although it may be one: its language is not in the table, or its runners take
    files of any name."""
    lang = language_of(path)
    known = not lang.any_name if lang else _ext(path) not in OTHER_CODE_EXTS
    return not known and not is_test_file(path) and not TEST_DIRS.isdisjoint(path.split(REPO_PATH_SEP)[:-1])


def _runner_end(argv: list[str], lang: Language) -> int:
    """-> the index after the last word of ARGV that runs the tests of LANG, 0 when ARGV holds none."""
    names = [os.path.basename(w) for w in argv]
    ends = [0]
    for runner in lang.runners:
        first, _, second = runner.partition(" ")
        for i in (i for i, name in enumerate(names) if name == first):
            if not second:
                ends.append(i + 1)
            elif second in names[i + 1 : i + 1 + RUNNER_WORD_GAP]:
                ends.append(names.index(second, i) + 1)
    end = max(ends)
    return end + 1 if end and names[end - 1] == "nextest" and names[end : end + 1] == ["run"] else end


def command_language(argv: list[str]) -> Language | None:
    """-> the language whose tests the command ARGV runs, None when no word of it is a runner of the table (a project script)."""
    found = {lang.name: lang for lang in LANGUAGES if _runner_end(argv, lang)}
    return next(iter(found.values())) if len(found) == 1 else None


def _script_text(root: str, argv: list[str]) -> str:
    """-> the text of the package.json script that the package manager call ARGV (`npm run x`, `npm test`) runs in ROOT, "" when there is none."""
    if not argv or os.path.basename(argv[0]) not in PACKAGE_MANAGERS:
        return ""
    folder = work_folder(root, argv)
    try:
        scripts = json.loads(text_of(root, os.path.join(folder or "", "package.json"))).get("scripts") or {}
    except (ValueError, AttributeError):
        return ""
    return next((str(scripts[w]) for w in argv[1:] if w in scripts), "") if isinstance(scripts, dict) else ""


def runner_language(root: str, argv: list[str]) -> Language | None:
    """-> the language whose tests the command ARGV runs in ROOT: a package manager runs what the script of the package.json says, which may be pytest."""
    return command_language(words_of(_script_text(root, argv))) or command_language(argv)


def work_folder(root: str, argv: list[str]) -> str | None:
    """-> the folder below ROOT that a package manager call ARGV runs its script in (`npm test -w packages/a`), "" for ROOT itself, None when ARGV names a
    package that is not found or several."""
    if not any(os.path.basename(w) in PACKAGE_MANAGERS for w in argv[:RUNNER_WORD_GAP]):
        return ""
    words = argv[: argv.index("--")] if "--" in argv else argv
    named = [b for a, b in itertools.pairwise(words) if a in PACKAGE_OPTS]
    named += [w.partition("=")[2] for w in words if "=" in w and w.partition("=")[0] in PACKAGE_OPTS]
    if not named:
        return ""
    folder = _package_folder(root, named[0]) if len(named) == 1 else None
    return None if folder is None else "" if folder == os.curdir else folder


def in_package(root: str, argv: list[str], files: list[str]) -> tuple[list[str], list[str]]:
    """-> (the FILES that the command ARGV can reach, by their path in the package it runs in (work_folder), those of other packages)."""
    folder = work_folder(root, argv)
    if not folder:
        return ([], list(files)) if folder is None else (list(files), [])
    mine = [f for f in files if f.startswith(folder + "/")]
    return [os.path.relpath(f, folder) for f in mine], [f for f in files if f not in mine]


def _package_folder(root: str, name: str) -> str | None:
    """-> the folder of the npm package NAME, a path below ROOT or the name in its package.json; None when it is not found."""
    if os.path.isdir(os.path.join(root, name)):
        return os.path.relpath(os.path.join(root, name), root)
    for pattern in ("*", "*/*"):
        for found in glob.glob(f"{pattern}/package.json", root_dir=root):
            if re.search(rf'"name"\s*:\s*"{re.escape(name)}"', text_of(root, found)):
                return os.path.dirname(found)
    return None


@functools.cache
def _glued(lang: Language) -> tuple[str, ...]:
    """-> the one-letter name options of LANG, which may hold their value in the same word (`-kexpr`)."""
    return tuple(o for o in lang.name_opts if len(o) == len("-k") and lang.unit == FILE_UNIT)


def picks_by_name(word: str, lang: Language) -> tuple[bool, bool]:
    """-> (WORD is an option of LANG that narrows a run by test name, its value is the next word)."""
    name, eq, _ = word.partition("=")
    if name in lang.name_opts:
        return True, not eq
    return name in lang.name_flags or (word.startswith(_glued(lang)) and not word.startswith("--") if _glued(lang) else False), False


def names_a_filter(argv: list[str], lang: Language) -> bool:
    """-> True when ARGV, a runner of LANG, picks its tests by name: for cargo a plain word (`cargo test store`), as its options pick a
    package or a target; for the others an option."""
    if lang.unit != CARGO_UNIT:
        return any(picks_by_name(w, lang)[0] for w in argv)
    end = _runner_end(argv, lang)
    if not end:
        return False
    valued = (*lang.value_opts, *lang.name_opts, *lang.rest_opts)
    rest = list(itertools.takewhile(lambda w: not re.search(SHELL_SYNTAX_RE, w), argv[end:]))
    return any(not w.startswith("-") and argv[i] not in valued for i, w in enumerate(rest, end - 1) if w)


def without_name_picks(argv: list[str], lang: Language) -> list[str]:
    """-> ARGV without the options that pick tests by name, those behind the runner word only: before it, a word belongs to another program."""
    end = _runner_end(argv, lang)
    if not end:
        return list(argv)
    out, skip = argv[:end], False
    for word in argv[end:]:
        if skip:
            skip = False
            continue
        drop, skip = picks_by_name(word, lang)
        if not drop:
            out.append(word)
    return out


def _split_rest(words: list[str], lang: Language) -> tuple[list[str], list[str]]:
    """-> (the WORDS for the runner, the words for the test program, cut down to those that pick no test)."""
    if not lang.rest or lang.rest not in words:
        return words, []
    at = words.index(lang.rest)
    head, rest = words[:at], words[at + 1 :]
    if lang.rest_opts:
        rest = [w for i, w in enumerate(rest) if w.startswith(lang.rest_opts) or (i and rest[i - 1] in lang.rest_opts)]
    return head, [lang.rest, *rest] if rest else []


def _kept_options(words: list[str], lang: Language) -> list[str]:
    """-> the options of WORDS with their values; packages, targets and name filters are left out."""
    out: list[str] = []
    before = ""
    for word in words:
        if word.startswith("-") or before in lang.value_opts:
            out.append(word)
        before = word
    return out


def units_named(line: str) -> list[str]:
    """-> the repo paths of the packages and targets that the test command LINE names in place of files: a folder for `go test ./internal/store/`, the file
    `tests/store.rs` for `cargo test --test store`; the whole module (`./...`) is left out."""
    argv = words_of(line)
    lang = command_language(argv)
    if lang is None or lang.unit not in (GO_UNIT, CARGO_UNIT):
        return []
    words = argv[_runner_end(argv, lang) :]
    if lang.unit == GO_UNIT:
        folders = (os.path.normpath(w.removesuffix("...")) for w in words if w.startswith("./"))
        return [f for f in folders if f != os.curdir]
    named = [b for a, b in itertools.pairwise(words) if a == "--test"] + [w.partition("=")[2] for w in words if w.startswith("--test=")]
    return [f"tests/{name}.rs" for name in named]


def _why_out(root: str, path: str, lang: Language, words: list[str], run) -> str:
    """-> why the command WORDS, a runner of LANG, builds the test file PATH without some or all of its tests, "" when it does not."""
    if lang.unit == GO_UNIT:
        return go_ignored(root, path, words, run)
    if lang.unit == CARGO_UNIT:
        crate = crate_of(root, path) or ""
        needed = [*re.findall(RUST_FEATURE_RE, text_of(root, path)), *target_off(root, crate, path, words)]
        off = features_off(root, crate, list(dict.fromkeys(needed)), words)
        return f"feature `{off[0]}` is off: what stands behind it did not run" if off else ""
    return STALE_BUILD if lang.unit == CTEST_UNIT and BUILD_WORDS.isdisjoint(words) else ""


def kept_out(root: str, files: list[str], argv: list[str], run=subprocess.run) -> dict[str, str]:
    """-> {file: why} of the test FILES of ROOT that the command ARGV builds without some or all of their tests: a Go build constraint, a Rust feature, a
    C++ program that was built before."""
    inner = (command_language(words_of(w)) for w in argv if " " in w)
    lang = command_language(argv) or next((found for found in inner if found), None)
    if lang is None:
        return {}
    words = [part for w in argv for part in (words_of(w) if " " in w else [w])]
    found = {path: _why_out(root, path, lang, words, run) for path in files}
    return {path: why for path, why in found.items() if why}


def unit_runs(argv: list[str], files: list[str], root: str) -> tuple[list[list[str]], list[str]] | None:
    """-> (the runs of FILES in ROOT with the runner and the options of the command ARGV, the files no run can name). None when ARGV holds no runner that
    takes packages or targets in place of files."""
    lang = command_language(argv)
    if lang is None or lang.unit not in (GO_UNIT, CARGO_UNIT):
        return None
    end = _runner_end(argv, lang)
    if lang.folder_opt in argv:
        return [], list(files)  # it runs in another folder, so the paths of this one do not hold there
    words, rest = _split_rest(without_name_picks(argv, lang)[end:], lang)
    units, left = units_of(root, files, lang, argv)
    return [[*argv[:end], *_kept_options(words, lang), *unit, *rest] for unit in units], left


def alone(cmd: str, target: tuple[str, ...]) -> str:
    """-> the command line CMD cut down to TARGET, a failed file, package or target as its output names it; "" when CMD is no direct call of one runner of the
    table: a script or a chain of commands does more than run tests, so TARGET alone would not stand for it."""
    argv = words_of(strip_qrun_prefix(cmd))
    lang = command_language(argv)
    if lang is None or lang.unit == CTEST_UNIT or re.search(SHELL_SYNTAX_RE, cmd):
        return ""
    if lang.unit == FILE_UNIT:
        return shlex.join([*argv, *target])
    end = _runner_end(argv, lang)
    words, rest = _split_rest(without_name_picks(argv, lang)[end:], lang)
    return shlex.join([*argv[:end], *_kept_options(words, lang), *target, *rest])


def _fill_ctest(argv: list[str], files: list[str]) -> list[str] | None:
    """-> the ctest command ARGV with its `-R {files}` set to the stems of FILES, None when it has no such option before the field."""
    at = argv.index(FILES_FIELD) if FILES_FIELD in argv else 0
    if not at or argv[at - 1] not in ("-R", "--tests-regex"):
        return None
    stems = sorted({re.escape(os.path.splitext(os.path.basename(f))[0]) for f in files})
    return [*argv[:at], f"^({'|'.join(stems)})$", *argv[at + 1 :]]


def _fill_units(argv: list[str], unit: list[str]) -> list[str]:
    """-> ARGV with the words of UNIT in place of the field. An option of ARGV that UNIT brings too is not doubled."""
    at = argv.index(FILES_FIELD)
    head = argv[: at - 1] if argv[at - 1] == unit[0] or argv[at - 1] == "--test" else argv[:at]
    if unit[0] == "--manifest-path" and {"-p", "--package", unit[0]} & set(argv):
        unit = unit[2:]
    return [*head, *unit, *argv[at + 1 :]]


def _fill_names(argv: list[str], files: list[str], lang: Language, root: str) -> tuple[list[str], list[str]]:
    """-> what fill gives for a runner ARGV of LANG that takes no paths: test names of ctest, packages or targets."""
    if lang.unit == CTEST_UNIT:
        filled = _fill_ctest(argv, files)
        return ([shlex.join(filled)], []) if filled else ([], files)
    units, unnamed = units_of(root, files, lang, argv)
    return [shlex.join(_fill_units(argv, unit)) for unit in units], unnamed


def _fill_shell(argv: list[str], files: list[str], root: str, prefix: str) -> tuple[list[str], list[str]] | None:
    """-> what fill gives for a shell call ARGV (`sh -c 'go test {files}'`): the command of the string that holds the field is filled, the rest stays as it
    is. None when ARGV is no such call."""
    at = next((i for i, w in enumerate(argv) if FILES_FIELD in w and " " in w), 0)
    if not at or os.path.basename(argv[0]) not in SHELL_RUNNER_WORDS or not re.fullmatch(SHELL_COMMAND_FLAG_RE, argv[at - 1]):
        return None
    if re.search(r"(?:^|[;&|(]\s*)cd\s", argv[at]):
        return [], list(files)  # the paths of ROOT do not hold in another folder
    parts = re.split(r"(&&|\|\||;|\|)", argv[at])
    here = next(i for i, part in enumerate(parts) if FILES_FIELD in part)
    if command_language(words_of(parts[here])) is None:
        return None
    cmds, left = fill(parts[here].strip(), files, root, prefix)
    return [
        shlex.join([*argv[:at], "".join([*parts[:here], f" {cmd} " if len(parts) > 1 else cmd, *parts[here + 1 :]]).strip(), *argv[at + 1 :]]) for cmd in cmds
    ], left


def fill(template: str, files: list[str], root: str, prefix: str = "") -> tuple[list[str], list[str]]:
    """-> (the commands that run the test FILES with the command setting TEMPLATE in ROOT, the files it cannot run). A runner that takes packages or targets
    gets those in place of the files; any other command gets the paths, below the folder PREFIX when given. A runner of the table never gets a file of
    another language."""
    argv = words_of(template)
    if shell := _fill_shell(argv, files, root, prefix):
        return shell
    lang = runner_language(root, argv)
    left = [f for f in files if lang and language_of(f) not in (lang, None)]
    mine = [f for f in files if f not in left]
    mine, far = (mine, []) if prefix else in_package(root, argv, mine)
    left += far
    if not mine:
        return [], left
    if lang is None or lang.unit == FILE_UNIT or FILES_FIELD not in argv:
        return [template.replace(FILES_FIELD, shlex.join(os.path.join(prefix, f) for f in mine))], left
    cmds, unnamed = _fill_names(argv, mine, lang, root)
    return cmds, [*left, *unnamed]


def fill_targets(template: str, targets: list[tuple[str, ...]]) -> str:
    """-> the command setting TEMPLATE with the words of TARGETS, as a red run named them (lang_failures.Failure.target), in place of its field."""
    words = [w for target in targets for w in target]
    argv = words_of(template)
    if FILES_FIELD in argv and argv.index(FILES_FIELD) and words and words[0].startswith("--"):
        return shlex.join(_fill_units(argv, words))
    return template.replace(FILES_FIELD, shlex.join(words))
