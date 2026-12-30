"""The packages and targets that a Go or Rust test file belongs to: how a run names them, whether a build leaves the file out, and whether a failure lies in
it. Used through lang_tests, which knows the commands."""

import glob
import itertools
import os
import re
import subprocess
import tomllib

from .configuration import GIT_TIMEOUT_S
from .configuration.languages import CARGO_UNIT, FILE_UNIT, GO_BUILD_RE, GO_PLATFORM_RE, GO_UNIT, Language


def text_of(root: str, path: str) -> str:
    """-> the text of the file PATH of ROOT, "" when it cannot be read."""
    try:
        with open(os.path.join(root, path), encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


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


def _manifest(root: str, package: str) -> dict:
    """-> the Cargo.toml of the crate in the folder PACKAGE; {} when it cannot be read."""
    try:
        return tomllib.loads(text_of(root, os.path.join(package, "Cargo.toml")))
    except tomllib.TOMLDecodeError:
        return {}


def _test_entry(root: str, package: str, rel: str) -> dict:
    """-> the `[[test]]` entry of the crate PACKAGE whose file is REL or lies in the folder of the main.rs it names, {} when there is none."""
    entries = [e for e in _manifest(root, package).get("test") or [] if isinstance(e, dict)]
    placed = [(os.path.normpath(e.get("path") or f"tests/{e.get('name')}.rs"), e) for e in entries]
    return next((e for path, e in placed if path == rel or (path.endswith("/main.rs") and rel.startswith(os.path.dirname(path) + "/"))), {})


def _cargo_target(root: str, package: str, path: str) -> list[str]:
    """-> the options that run the tests of the file PATH of the crate in the folder PACKAGE; [] when its target is not clear."""
    base = os.path.join(root, package)
    rel = os.path.relpath(path, package or os.curdir)
    if name := _test_entry(root, package, rel).get("name"):
        return ["--test", name]
    parts = rel.split(os.sep)
    if parts[0] == "tests":
        if (_manifest(root, package).get("package") or {}).get("autotests") is False:
            return []
        if len(parts) == len(("tests", "x.rs")):
            return ["--test", os.path.splitext(parts[1])[0]]
        return ["--test", parts[1]] if os.path.isfile(os.path.join(base, "tests", parts[1], "main.rs")) else []
    lib = ["--lib"] if os.path.isfile(os.path.join(base, "src", "lib.rs")) else []
    has_bins = os.path.isfile(os.path.join(base, "src", "main.rs")) or os.path.isdir(os.path.join(base, "src", "bin"))
    return [*lib, *(["--bins"] if has_bins else [])] if parts[0] == "src" else []


def _values(argv: list[str], *names: str) -> list[str]:
    """-> the values that the options NAMES have in ARGV, cut at commas and blanks."""
    given = [b for a, b in itertools.pairwise(argv) if a in names] + [w.partition("=")[2] for w in argv if w.partition("=")[0] in names]
    return [v for value in given for v in re.split(r"[,\s]+", value) if v]


def features_off(root: str, package: str, needed: list[str], argv: list[str]) -> list[str]:
    """-> the features among NEEDED that the cargo command ARGV does not turn on in the crate PACKAGE."""
    if "--all-features" in argv:
        return []
    table = _manifest(root, package).get("features") or {}
    on, todo = set[str](), [*_values(argv, "--features", "-F"), *([] if "--no-default-features" in argv else ["default"])]
    while todo:
        name = todo.pop().rpartition("/")[2]
        if name not in on:
            on.add(name)
            todo.extend(table.get(name) or [])
    return [f for f in needed if f not in on]


def _cargo_units(root: str, files: list[str], argv: list[str]) -> tuple[list[list[str]], list[str]]:
    """-> (per crate the options that run the targets of FILES, the files whose target is not clear or that the command ARGV cannot build)."""
    crates: dict[str, list[str]] = {}
    left = []
    for f in files:
        package = _above(root, f, "Cargo.toml")
        target = _cargo_target(root, package, f) if package is not None else []
        if package is None or not target or target_off(root, package, f, argv):
            left.append(f)
            continue
        have = crates.setdefault(package, ["--manifest-path", f"{package}/Cargo.toml"] if package else [])
        if target[0] != "--test" or target[1] not in have:
            have.extend(t for t in target if t == "--test" or t not in have)
    return list(crates.values()), left


def target_off(root: str, package: str, path: str, argv: list[str]) -> list[str]:
    """-> the `required-features` of the target of the file PATH that the cargo command ARGV does not turn on: cargo refuses to run it."""
    entry = _test_entry(root, package, os.path.relpath(path, package or os.curdir))
    return features_off(root, package, entry.get("required-features") or [], argv)


def go_ignored(root: str, path: str, argv: list[str], run=subprocess.run) -> str:
    """-> why the Go test file PATH is not in the run ARGV, "" when it is. Only a file with a build constraint, in its text or its name, is asked for."""
    rule = re.search(GO_BUILD_RE, text_of(root, path))
    if not rule and not re.search(GO_PLATFORM_RE, path):
        return ""
    what = f"the build constraint `{rule[1].strip()}`" if rule else "the platform in its name"
    tags = _values(argv, "-tags", "--tags")
    cmd = ["go", "list", "-e", *(["-tags", ",".join(tags)] if tags else []), "-f", "{{range .IgnoredGoFiles}}{{.}}\n{{end}}", "./" + os.path.dirname(path)]
    try:
        done = run(cmd, cwd=root, capture_output=True, text=True, timeout=GIT_TIMEOUT_S, check=False)
    except (OSError, subprocess.SubprocessError):
        return f"{what} could not be checked"
    if done.returncode:
        return f"{what} could not be checked"
    return f"{what} keeps it out" if os.path.basename(path) in done.stdout.split() else ""


def crate_of(root: str, path: str) -> str | None:
    """-> the folder of the crate that holds the Rust file PATH, "" for ROOT itself, None outside a crate."""
    return _above(root, path, "Cargo.toml")


def units_of(root: str, files: list[str], lang: Language, argv: list[str]) -> tuple[list[list[str]], list[str]]:
    """-> (the words that name FILES in each run of the command ARGV, a runner of LANG, in ROOT, the files that no run can name)."""
    if lang.unit == GO_UNIT:
        return _go_units(root, files)
    if lang.unit == CARGO_UNIT:
        return _cargo_units(root, files, argv)
    return ([list(files)], []) if lang.unit == FILE_UNIT else ([], list(files))


def _first_match(path: str, regex: str) -> str:
    """-> group 1 of the first match of REGEX in the file PATH, "" when there is none."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            found = re.search(regex, fh.read(), re.M)
    except OSError:
        return ""
    return found[1] if found else ""


def go_package(root: str, path: str) -> str:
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
        return target[0] == go_package(root, path)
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
        module = go_package(root, "x.go")
        folder = target[0].removeprefix(module).lstrip("/")
        return bool(module) and target[0].startswith(module) and os.path.isdir(os.path.join(root, folder))
    if unit == CARGO_UNIT and "--test" in target:
        name = target[target.index("--test") + 1]
        crates = ("", *_crates(root))
        listed = any(e.get("name") == name for d in crates for e in _manifest(root, d).get("test") or [])
        return listed or any(os.path.exists(os.path.join(root, d, "tests", t)) for d in crates for t in (f"{name}.rs", name))
    return unit == CARGO_UNIT or os.path.isfile(os.path.join(root, target[0]))


def _crates(root: str) -> list[str]:
    """-> the folders of the crates one or two levels below ROOT."""
    return [os.path.dirname(m) for pattern in ("*", "*/*") for m in glob.glob(f"{pattern}/Cargo.toml", root_dir=root)]
