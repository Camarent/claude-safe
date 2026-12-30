"""Test-line and changed-test selection for testrun: split a Test line into argv, find the test files a job diff changed, and read a red command's verdict. Helpers take the worktree path as an argument; testrun calls them."""

import os
import re
import shlex
import subprocess
from typing import NamedTuple

from . import gitx, lang_failures, lang_tests
from .configuration import (
    AFFECTED_RUN_MAX,
    AFFECTED_SKIP_DIRS,
    BLOCKED,
    FAIL,
    GIT_TIMEOUT_S,
    MARKER_NODE_SEP,
    REPO_PATH_SEP,
    SHELL_COMMAND_FLAG_RE,
    SHELL_RUNNER_WORDS,
)
from .configuration import (
    JOB_CHECK_TAIL_LINES as TAIL_LINES,
)
from .configuration.languages import CARGO_UNIT, GO_UNIT
from .shellwords import drop_redirects, split_commands

BLOCKED_EXIT = (126, 127)  # not executable / command not found


split = lang_tests.words_of  # the argv of a Test line part


def _picker(argv):
    """-> the language whose name filters ARGV may hold; Python for a project script, which names no runner."""
    return lang_tests.command_language(argv) or lang_tests.language_of("test.py")


def argv_selectors(argv):
    """-> the test-file arguments of ARGV: tokens whose path (before a pytest `::` node id) is a test file (lang_tests.is_test_file). The value of an option
    that picks tests by name (`--deselect tests/test_b.py::x`) is not a test-file argument."""
    lang = _picker(argv)
    out: list[str] = []
    skip = False  # the word before was a bare name filter, so this word is its value
    for t in argv:
        if skip:
            skip = False
            continue
        picks, skip = lang_tests.picks_by_name(t, lang)
        if not picks and lang_tests.is_test_file(os.path.normpath(t.split(MARKER_NODE_SEP)[0])):
            out.append(t)
    return out


def shell_argv(argv):
    """-> True when ARGV runs a shell string: a SHELL_RUNNER_WORDS word (by basename) with a SHELL_COMMAND_FLAG_RE word (-c, -lc, -xc) somewhere after it, before the first test-file argument. Options may sit between the two (`bash -e -c`). Such a string is opaque, so no test file can be handed to it as an argument."""
    for i, word in enumerate(argv):
        if os.path.basename(word) not in SHELL_RUNNER_WORDS:
            continue
        for later in argv[i + 1 :]:
            if argv_selectors([later]):
                break
            if re.fullmatch(SHELL_COMMAND_FLAG_RE, later):
                return True
    return False


def test_class(name):
    """-> the runner class of the test file NAME (a pytest node id is cut off): the name of its language, else the bare extension."""
    lang = lang_tests.language_of(name)
    return lang.name if lang else os.path.splitext(name.split(MARKER_NODE_SEP)[0])[1].lstrip(".")


def _kept_tail(words, cwd, lang):
    """-> the words of a Test line tail that a changed-test run keeps: options (not the name filters of LANG, with their value), the value of a kept option
    (`-m browser`), path words (`tests/unit`) and bare words naming an existing directory under CWD (`tests`). Other bare words are dropped."""
    out = []
    after_opt = False  # the word before was a kept option, so this word is its value
    skip_value = False  # the word before was a dropped option, so this word is its value
    for w in words:
        if skip_value:
            skip_value = after_opt = False
            continue
        drop, skip_value = lang_tests.picks_by_name(w, lang)
        if drop:
            after_opt = False
        elif w.startswith("-"):
            out.append(w)
            after_opt = True
        else:
            if after_opt or REPO_PATH_SEP in w or os.path.isdir(os.path.join(cwd, w)):
                out.append(w)
            after_opt = False
    return out


def _command_words(part):
    """-> the words of the first command of the Test line part PART: cut at a pipe or `;`, without its redirects and their targets."""
    return split(drop_redirects(split_commands(part)[0]))


class LineRunner(NamedTuple):
    """The part of a Test line that runs test files: its argv before the first test file and the options after the last one, both without name filters, and
    whether it takes repo paths (else bare file names). ARGV is the whole command, FOLDER the package folder it runs in (lang_tests.work_folder)."""

    argv: list[str]
    prefix: list[str]
    by_path: bool
    tail: list[str]
    folder: str | None = ""


def _runner_of(argv, cwd):
    """-> (class, LineRunner) of the Test line command ARGV, None when it names no test file after a runner word and no runner that takes packages."""
    sel, lang = argv_selectors(argv), lang_tests.command_language(argv)
    if not sel or not argv.index(sel[0]):
        return (lang.name, LineRunner(argv, [], True, [])) if lang and lang.unit in (CARGO_UNIT, GO_UNIT) else None
    at, own = argv.index(sel[0]), lang_tests.language_of(sel[0]) or _picker(argv)
    prefix = lang_tests.without_name_picks(argv[:at], own)
    tail, folder = _kept_tail([t for t in argv[at + 1 :] if t not in sel], cwd, own), lang_tests.work_folder(cwd, argv)
    return test_class(sel[0]), LineRunner(argv, prefix, REPO_PATH_SEP in sel[0] or folder != "", tail, folder)


def line_runners(parts, cwd):
    """-> {class of test file: LineRunner} of the Test line PARTS; the first runner of a class counts. A shell-string part (shell_argv) is never a runner."""
    out: dict[str, LineRunner] = {}
    for part in parts:
        argv = _command_words(part)
        found = None if shell_argv(argv) else _runner_of(argv, cwd)
        if found:
            out.setdefault(*found)
    return out


def runs_of(line_runner, files, cwd):
    """-> (the commands that run the test FILES in CWD with LINE_RUNNER, the files it cannot run): whole packages or targets for a runner that takes those.
    A runner that works in one package takes the files of that package only, by their path in it."""
    units = lang_tests.unit_runs(line_runner.argv, files, cwd)
    if units is not None:
        return units
    if line_runner.folder != "":
        folder = line_runner.folder
        mine = [f for f in files if folder is not None and f.startswith(folder + "/")]
        runs = [[*line_runner.prefix, *(os.path.relpath(f, folder) for f in mine), *line_runner.tail]] if mine else []
        return runs, [f for f in files if f not in mine]
    names = files if line_runner.by_path else [os.path.basename(n) for n in files]
    return [[*line_runner.prefix, *names, *line_runner.tail]], []


def line_selectors(parts, cwd):
    """-> the test-file arguments of the Test line PARTS, as paths of CWD: a package manager call that runs in one package names them from there."""
    out = []
    for argv in map(split, parts):
        folder = lang_tests.work_folder(cwd, argv)
        out += [os.path.join(folder, s) if folder else s for s in argv_selectors(argv)]
    return out


def fits_several(name, selectors, files):
    """-> the first of the Test line arguments SELECTORS that names NAME by the end of its path and names another one of the tracked FILES too, "" when none
    does: which of them the Test line runs is not known."""
    for s in selectors:
        path = os.path.normpath(s.split(MARKER_NODE_SEP)[0])
        fits = [f for f in files if f.endswith("/" + path)] if path not in files else []
        if len(fits) > 1 and name in fits:
            return path
    return ""


def is_selected(name, selectors, files=()):
    """-> True when one of the Test line arguments SELECTORS names the changed test file NAME: its path, or its bare file name. One that is the path of
    another one of the tracked FILES names that one only."""
    paths = [p for p in (os.path.normpath(s.split(MARKER_NODE_SEP)[0]) for s in selectors) if p == name or p not in files]
    return any(p in (name, os.path.basename(name)) or name.endswith("/" + p) or p.endswith("/" + name) for p in paths)


def not_selected(cwd, runnable, selectors):
    """-> (the RUNNABLE test files that no argument of SELECTORS names, {file: the argument that names it and another file too})."""
    files = (gitx.try_out(cwd, "ls-files", "--cached", "--others", "--exclude-standard") or "").splitlines()
    unsure = {n: s for n in runnable if (s := fits_several(n, selectors, files))}
    return [n for n in runnable if n not in unsure and not is_selected(n, selectors, files)], unsure


class ChangedTests(NamedTuple):
    """The changed test files of a job: those to run, those in a folder no runner searches, and code files of a test folder that no rule reads as a test."""

    runnable: list[str]
    skipped: list[str]
    unknown: list[str]


def changed_test_files(cwd, base):
    """-> the ChangedTests that the job diff against BASE changes or adds and that exist in CWD, as sorted repo paths. A source file that holds tests of its
    own counts as a test file. A file under an AFFECTED_SKIP_DIRS folder is skipped (the runner cannot discover it). Deleted files and helpers of a language
    the table holds (conftest) are in none."""
    tracked = gitx.try_out(cwd, "diff", "--name-only", "--diff-filter=d", base, timeout=GIT_TIMEOUT_S) or ""
    new = gitx.try_out(cwd, "ls-files", "--others", "--exclude-standard", timeout=GIT_TIMEOUT_S) or ""
    names = {n for n in (*tracked.splitlines(), *new.splitlines()) if n and os.path.isfile(os.path.join(cwd, n))}
    found = ChangedTests([], [], [])
    for name in sorted(names):
        in_skipped_dir = any(p in AFFECTED_SKIP_DIRS for p in name.split(REPO_PATH_SEP)[:-1])
        if lang_tests.holds_tests(cwd, name):
            (found.skipped if in_skipped_dir else found.runnable).append(name)
        elif (lang_tests.maybe_test(name) or lang_tests.is_helper(cwd, name)) and not in_skipped_dir:
            found.unknown.append(name)
    return found


def split_by_runner(todo, runners):
    """-> (groups, rest): TODO files grouped by their runner class when RUNNERS (class -> prefix) holds that class, the rest in REST."""
    groups: dict[str, list[str]] = {}
    rest: list[str] = []
    for n in todo:
        cls = test_class(n)
        if cls in runners:
            groups.setdefault(cls, []).append(n)
        else:
            rest.append(n)
    return groups, rest


def affected_file(cwd, item):
    """-> the repo path of one `Affected tests:` entry in CWD, or "" when it is no test file to run (lang_tests.is_test_file, any language): prose after
    the path is dropped, a path that is not a file is skipped, a bare name is looked up under the tree."""
    words = item.replace("`", " ").split()
    name = words[0] if words else ""
    if not name or not (lang_tests.is_test_file(name) or (os.path.isfile(os.path.join(cwd, name)) and lang_tests.holds_inline_test(cwd, name))):
        return ""
    if os.path.isfile(os.path.join(cwd, name)):
        return name
    if "/" in name:
        return ""
    for root, dirs, files in os.walk(cwd):
        dirs[:] = [x for x in dirs if x not in AFFECTED_SKIP_DIRS]
        if name in files:
            return os.path.relpath(os.path.join(root, name), cwd)
    return ""


def not_run_note(n):
    """-> the note for N `Affected tests:` entries that are no runnable test file."""
    return f"{n} Affected entry(ies) not run: no such test file in the job tree, or a file the project's affected_test_cmd cannot run"


def affected_cmds(template, listed, cwd="."):
    """-> (commands, note): the project's `affected_test_cmd` TEMPLATE for the first AFFECTED_RUN_MAX runnable files of LISTED, the
    task's `Affected tests:` line (see
    affected_file; lang_tests.fill), and a note when entries are left out: over the cap, or not a test file the command can run. No runnable file at all
    gives no command and the not-run note."""
    items = [f.strip() for f in listed.split(",") if f.strip()]
    if not template or not items:
        return [], ""
    if shell_argv(split(template)):
        return [], not_run_note(len(items))
    files = [f for f in (affected_file(cwd, i) for i in items) if f]
    cmds, left = lang_tests.fill(template, files[:AFFECTED_RUN_MAX], cwd)
    rest, unfit = len(files) - AFFECTED_RUN_MAX, len(items) - len(files) + len(left)
    notes = [f"{rest} Affected test file(s) over the cap of {AFFECTED_RUN_MAX} not run here; the final test runs them"] if rest > 0 else []
    return cmds, "; ".join([*notes, *([not_run_note(unfit)] if unfit else [])])


def _changed_paths(cwd):
    """-> the files the job changed: those git status lists and those of the last commit; [] without git."""
    try:
        status = gitx.run(cwd, "status", "--porcelain", "-z", "-uall", timeout=GIT_TIMEOUT_S).stdout
        last = gitx.run(cwd, "diff", "--name-only", "-z", "HEAD~1", "HEAD", timeout=GIT_TIMEOUT_S).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    # -z: raw names, NUL-separated (a rename lists its old name as its own entry, harmless here)
    return [os.path.join(cwd, n) for n in (*(ln[3:] for ln in status.split("\0")), *last.split("\0")) if n]


def _imported_by_changes(cwd, lang, package):
    """True when a changed or new file under cwd imports PACKAGE: a Python file by an import line, any other language by the package's name in the file."""
    python = lang.name == "python"
    pat = re.compile(rf"^\s*(import|from)\s+{re.escape(package)}\b" if python else re.escape(package), re.M)
    for path in _changed_paths(cwd):
        if os.path.isfile(path) and (not python or path.endswith(".py")):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    if pat.search(f.read()):
                        return True
            except OSError:
                continue
    return False


def _in_tree(cwd, lang, package):
    """True when the job tree under cwd holds a package folder or a module file named PACKAGE. AFFECTED_SKIP_DIRS (.git, .wt, ...) are not searched."""
    names = {package, *(f"{package}.{ext}" for ext in lang.exts)}
    for _root, dirs, files in os.walk(cwd):
        dirs[:] = [x for x in dirs if x not in AFFECTED_SKIP_DIRS]
        if package in dirs or names & set(files):
            return True
    return False


def red_verdict(cwd, c, p):
    """-> (BLOCKED or FAIL, note) of a Test line C that exited non-zero in process P: a missing third-party package or command is BLOCKED; a repo module
    missing from the import (in the job tree, or imported by the change), or a red test, is FAIL."""
    full = (p.stdout + p.stderr).strip()
    out = "\n".join(full.splitlines()[-TAIL_LINES:])
    missing = lang_failures.missing_package(full)
    if missing:
        lang, name = missing
        package = {"python": name.split(".")[0], "cpp": os.path.basename(name)}.get(lang.name, name)
        if not (_in_tree(cwd, lang, package) or _imported_by_changes(cwd, lang, package)):
            return BLOCKED, f"`{c}` cannot run (module {name} not installed):\n{out}"
        # a repo module or the dev's own bad import: a red test
        return FAIL, f"`{c}` exited {p.returncode}: repo-local or changed-code import {name} fails:\n{out}"
    if p.returncode in BLOCKED_EXIT or "command not found" in full:
        return BLOCKED, f"`{c}` cannot run (exit {p.returncode}; missing command):\n{out}"
    return FAIL, f"`{c}` exited {p.returncode}:\n{out}"


def judged(cwd, c, p, notes, empty):
    """-> what testrun._run_line returns for the finished process P of the command C."""
    output = (p.stdout or "") + (p.stderr or "")
    if empty is not None and (lang_failures.not_started(output) if p.returncode else lang_failures.ran_no_test(output)):
        empty.append(c)
        return None
    if p.returncode != 0:
        return red_verdict(cwd, c, p)
    nothing = lang_failures.picked_nothing(shlex.split(c), output)
    if notes is not None and not nothing and lang_failures.ran_no_test(output):
        notes.append(f"NOT CHECKED: `{c}` exited 0, but it held no test")
    return (FAIL, f"`{c}` exited 0, but {nothing}") if nothing else None
