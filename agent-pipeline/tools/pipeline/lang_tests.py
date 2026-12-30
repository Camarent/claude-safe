"""The test files and the test commands of any language, read from the table configuration.languages: is a file a test, which language does a command test,
how is one changed test file run. A file or command the table does not cover is handed back, so the caller can name it as not run."""

import functools
import glob
import itertools
import os
import re
import shlex

from .configuration import AFFECTED_NOT_TEST_PATHS, AFFECTED_SKIP_FILE, AFFECTED_TEST_NAME_RE, MARKER_NODE_SEP, REPO_PATH_SEP
from .configuration.languages import CARGO_UNIT, CTEST_UNIT, FILE_UNIT, GO_UNIT, LANGUAGES, OTHER_CODE_EXTS, TEST_DIRS, Language
from .configuration.planning_testcmd import SHELL_SYNTAX_RE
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
    if not lang or not lang.inline:
        return False
    with open(os.path.join(root, path), encoding="utf-8", errors="replace") as fh:
        return re.search(lang.inline, fh.read()) is not None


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


def _above(root: str, path: str, marker: str) -> str | None:
    """-> the nearest folder above the file PATH that holds MARKER, relative to ROOT ("" = ROOT itself), None when none does."""
    folder = os.path.dirname(path)
    while True:
        if os.path.isfile(os.path.join(root, folder, marker)):
            return folder
        if not folder:
            return None
        folder = os.path.dirname(folder)


def _go_units(root: str, files: list[str]) -> tuple[list[list[str]], list[str]]:
    """-> ([the package folders of FILES], the files of another module, which a run from ROOT cannot reach)."""
    whole = os.path.isfile(os.path.join(root, "go.work"))
    here = [f for f in files if _above(root, f, "go.mod") == "" or (whole and _above(root, f, "go.mod") is not None)]
    units = list(dict.fromkeys("./" + os.path.dirname(f) for f in here))
    return ([units] if units else []), [f for f in files if f not in here]


def _cargo_target(root: str, package: str, path: str) -> list[str]:
    """-> the options that run the tests of the file PATH of the crate in the folder PACKAGE; [] when its target is not clear."""
    base = os.path.join(root, package)
    parts = os.path.relpath(path, package or os.curdir).split(os.sep)
    if parts[0] == "tests":
        if len(parts) == len(("tests", "x.rs")):
            return ["--test", os.path.splitext(parts[1])[0]]
        return ["--test", parts[1]] if os.path.isfile(os.path.join(base, "tests", parts[1], "main.rs")) else []
    lib = ["--lib"] if os.path.isfile(os.path.join(base, "src", "lib.rs")) else []
    has_bins = os.path.isfile(os.path.join(base, "src", "main.rs")) or os.path.isdir(os.path.join(base, "src", "bin"))
    return [*lib, *(["--bins"] if has_bins else [])] if parts[0] == "src" else []


def _cargo_units(root: str, files: list[str]) -> tuple[list[list[str]], list[str]]:
    """-> (per crate the options that run the targets of FILES, the files whose target is not clear)."""
    crates: dict[str, list[str]] = {}
    left = []
    for f in files:
        package = _above(root, f, "Cargo.toml")
        target = _cargo_target(root, package, f) if package is not None else []
        if package is None or not target:
            left.append(f)
            continue
        have = crates.setdefault(package, ["--manifest-path", f"{package}/Cargo.toml"] if package else [])
        if target[0] != "--test" or target[1] not in have:
            have.extend(t for t in target if t == "--test" or t not in have)
    return list(crates.values()), left


def units_of(root: str, files: list[str], lang: Language) -> tuple[list[list[str]], list[str]]:
    """-> (the words that name FILES in each run of a runner of LANG in ROOT, the files that no run can name)."""
    if lang.unit == GO_UNIT:
        return _go_units(root, files)
    if lang.unit == CARGO_UNIT:
        return _cargo_units(root, files)
    return ([list(files)], []) if lang.unit == FILE_UNIT else ([], list(files))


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
    units, left = units_of(root, files, lang)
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


def _first_match(path: str, regex: str) -> str:
    """-> group 1 of the first match of REGEX in the file PATH, "" when there is none."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            found = re.search(regex, fh.read(), re.M)
    except OSError:
        return ""
    return found[1] if found else ""


def _go_package(root: str, path: str) -> str:
    """-> the import path of the package that holds the Go file PATH, "" outside a module."""
    module = _above(root, path, "go.mod")
    if module is None:
        return ""
    name = _first_match(os.path.join(root, module, "go.mod"), r"^module\s+\"?([^\s\"]+)")
    folder = os.path.relpath(os.path.dirname(path) or os.curdir, module or os.curdir)
    return name if folder == os.curdir else f"{name}/{folder}"


def lies_in(root: str, path: str, target: tuple[str, ...], unit: str) -> bool:
    """-> True when the tests of the file PATH of ROOT run in TARGET, the place of a failure (lang_failures.Failure.target) of the kind UNIT."""
    if not target:
        return False
    if unit == GO_UNIT:
        return target[0] == _go_package(root, path)
    if unit != CARGO_UNIT:
        return target[0] in (path, os.path.basename(path)) or (os.path.isabs(target[0]) and target[0].endswith("/" + path))
    crate = _above(root, path, "Cargo.toml")
    if crate is None:
        return False
    own, words = _cargo_target(root, crate, path), [*target, ""]
    named = words[words.index("-p") + 1] if "-p" in words else ""
    if named and named != _first_match(os.path.join(root, crate, "Cargo.toml"), r"^name\s*=\s*\"([^\"]+)\""):
        return False
    return own == [w for w in target if w in own] if "--test" in own else bool({"--lib", "--bin"} & {w.removesuffix("s") for w in own} & set(target))


def target_exists(root: str, target: tuple[str, ...], unit: str) -> bool:
    """-> True when TARGET, the place of a failure of the kind UNIT, is in the checkout ROOT; False too when the output did not say the place."""
    if not target:
        return False
    if unit == GO_UNIT:
        module = _go_package(root, "x.go")
        folder = target[0].removeprefix(module).lstrip("/")
        return bool(module) and target[0].startswith(module) and os.path.isdir(os.path.join(root, folder))
    if unit == CARGO_UNIT and "--test" in target:
        name = target[target.index("--test") + 1]
        return any(os.path.exists(os.path.join(root, d, "tests", t)) for d in ("", *_crates(root)) for t in (f"{name}.rs", name))
    return unit == CARGO_UNIT or os.path.isfile(os.path.join(root, target[0]))


def _crates(root: str) -> list[str]:
    """-> the folders of the crates one or two levels below ROOT."""
    return [os.path.dirname(m) for pattern in ("*", "*/*") for m in glob.glob(f"{pattern}/Cargo.toml", root_dir=root)]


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


def fill(template: str, files: list[str], root: str, prefix: str = "") -> tuple[list[str], list[str]]:
    """-> (the commands that run the test FILES with the command setting TEMPLATE in ROOT, the files it cannot run). A runner that takes packages or targets
    gets those in place of the files; any other command gets the paths, below the folder PREFIX when given. A runner of the table never gets a file of
    another language."""
    argv = words_of(template)
    lang = command_language(argv)
    mine = [f for f in files if lang is None or language_of(f) in (lang, None)]
    left = [f for f in files if f not in mine]
    if not mine:
        return [], left
    if lang is None or lang.unit == FILE_UNIT or FILES_FIELD not in argv:
        return [template.replace(FILES_FIELD, shlex.join(os.path.join(prefix, f) for f in mine))], left
    if lang.unit == CTEST_UNIT:
        filled = _fill_ctest(argv, mine)
        return ([shlex.join(filled)], left) if filled else ([], files)
    units, unnamed = units_of(root, mine, lang)
    return [shlex.join(_fill_units(argv, unit)) for unit in units], [*left, *unnamed]


def fill_targets(template: str, targets: list[tuple[str, ...]]) -> str:
    """-> the command setting TEMPLATE with the words of TARGETS, as a red run named them (lang_failures.Failure.target), in place of its field."""
    words = [w for target in targets for w in target]
    argv = words_of(template)
    if FILES_FIELD in argv and argv.index(FILES_FIELD) and words and words[0].startswith("--"):
        return shlex.join(_fill_units(argv, words))
    return template.replace(FILES_FIELD, shlex.join(words))
