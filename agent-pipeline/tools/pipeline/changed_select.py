"""Test-line and changed-test selection for testrun: split a Test line into argv, find the test files a job diff changed, and read a red command's verdict. Helpers take the worktree path as an argument; testrun calls them."""

import os
import re
import shlex
import subprocess

from . import gitx
from .configuration import (
    AFFECTED_DROP_OPTS,
    AFFECTED_NOT_TEST_PATHS,
    AFFECTED_SKIP_DIRS,
    AFFECTED_SKIP_FILE,
    AFFECTED_TEST_NAME_RE,
    BLOCKED,
    FAIL,
    GIT_TIMEOUT_S,
    MARKER_NODE_SEP,
    REPO_PATH_SEP,
    SHELL_COMMAND_FLAG_RE,
    SHELL_RUNNER_WORDS,
)
from .configuration import (
    CHECK_TAIL_LINES as TAIL_LINES,
)
from .pytest_words import marker_runs

SKIPPED_FOLDER = "in a folder of third-party or generated files"
SUPPORT_FILE = "a test support file, not run alone"
NOT_A_FILE = "not a file"
FILTERED = "{why}; a Test line runs only some of its tests, picked by name or by marker"
BLOCKED_EXIT = (126, 127)  # not executable / command not found


def split(line):
    """-> the argv of a Test line part LINE; [] when its quoting does not parse (such a line names no test file)."""
    try:
        return shlex.split(line)
    except ValueError:
        return []


def argv_selectors(argv):
    """-> the test-file arguments of ARGV: tokens whose path (before a pytest `::` node id) has a test file name
    (AFFECTED_TEST_NAME_RE on the basename). The value of a bare AFFECTED_DROP_OPTS option
    (`--deselect tests/test_b.py::x`) is not a test-file argument."""
    out: list[str] = []
    drop_value = False  # the word before was a bare AFFECTED_DROP_OPTS option, so this word is its value
    for t in argv:
        if drop_value:
            drop_value = False
        elif t in AFFECTED_DROP_OPTS:
            drop_value = True
        elif t.partition("=")[0] in AFFECTED_DROP_OPTS:
            continue  # `--deselect=tests/test_b.py::x`: the value is in this word
        elif t.startswith("-k") and not t.startswith("--"):
            continue  # `-klisted_once`: the value is in this word
        elif re.fullmatch(AFFECTED_TEST_NAME_RE, os.path.basename(t.split(MARKER_NODE_SEP)[0])):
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


def changed_test_files(cwd, base):
    """-> test_files of the paths the job diff against BASE changes or adds in CWD, untracked files too."""
    tracked = gitx.try_out(cwd, "diff", "--name-only", "--diff-filter=d", base, timeout=GIT_TIMEOUT_S) or ""
    new = gitx.try_out(cwd, "ls-files", "--others", "--exclude-standard", timeout=GIT_TIMEOUT_S) or ""
    return test_files(cwd, [*tracked.splitlines(), *new.splitlines()])


def has_test_name(path):
    """-> True when the repo path PATH has a test file name in any language (AFFECTED_TEST_NAME_RE on the basename)."""
    return path not in AFFECTED_NOT_TEST_PATHS and re.fullmatch(AFFECTED_TEST_NAME_RE, os.path.basename(path)) is not None


def test_files(cwd, paths):
    """-> (files, {file: reason}): the test files among the repo paths PATHS that exist in CWD, sorted, and those
    of them under an AFFECTED_SKIP_DIRS folder, never run. Helpers (basename not AFFECTED_TEST_NAME_RE, conftest) are in neither."""
    names = sorted(n for n in set(paths) if has_test_name(n) and os.path.isfile(os.path.join(cwd, n)))
    skipped = {n: SKIPPED_FOLDER for n in names if not set(AFFECTED_SKIP_DIRS).isdisjoint(n.split(REPO_PATH_SEP)[:-1])}
    return [n for n in names if n not in skipped], skipped


def _picks_by_name(argv):
    """-> True when ARGV has an option that picks tests by name (AFFECTED_DROP_OPTS), its value in the next word, after `=`, or joined (`-kname`)."""
    return any(w.partition("=")[0] in AFFECTED_DROP_OPTS or (w.startswith("-k") and not w.startswith("--")) for w in argv)


def _picks_by_marker(part):
    """-> True when PART is a pytest call with a non-empty `-m EXPR` marker, which selects some of its tests.
    `-m ""` selects all; `python -m pytest` is no marker."""
    return any(expr for expr, _files in marker_runs(part))


def split_named(files, parts):
    """-> (the FILES that no Test line part of PARTS runs in full, those of them that a part names). A part names a file by its path or by the end of it
    (a bare file name). It runs the file in part when it names only node ids of it or picks tests by name or by a `-m` marker;
    any other option is trusted: the line is green, and which tests it is for is the plan's choice."""
    named = []
    for part in parts:
        argv = split(part)
        if names := argv_selectors(argv):
            named.append((names, _picks_by_name(argv) or _picks_by_marker(part)))

    def is_named(path, name):
        file = os.path.normpath(name.split(MARKER_NODE_SEP)[0])
        return path == file or path.endswith(REPO_PATH_SEP + file)

    todo, cut = [], set()
    for path in files:
        partial = [by_name or MARKER_NODE_SEP in n for names, by_name in named for n in names if is_named(path, n)]
        if all(partial):
            todo.append(path)
            cut.update([path] if partial else [])
    return todo, cut


def affected_entry(cwd, item):
    """-> (repo path, reason not to run it) of one `Affected tests:` entry in CWD. Prose after the path is dropped; a bare name is looked up under the
    tree. Any file runs, whatever its name is: the plan named it. ("", "") when nothing in the tree has that name."""
    words = item.replace("`", " ").split()
    name = words[0] if words else ""
    path = name if name and os.path.exists(os.path.join(cwd, name)) else _find(cwd, name)
    if not path:
        return "", ""
    if os.path.basename(path) == AFFECTED_SKIP_FILE:
        return path, SUPPORT_FILE
    return path, "" if os.path.isfile(os.path.join(cwd, path)) else NOT_A_FILE


def _find(cwd, name):
    """-> the repo path of the first file called NAME (a bare name) in the tree CWD, "" when none; AFFECTED_SKIP_DIRS are not searched."""
    if not name or "/" in name:
        return ""
    for root, dirs, files in os.walk(cwd):
        dirs[:] = [x for x in dirs if x not in AFFECTED_SKIP_DIRS]
        if name in files:
            return os.path.relpath(os.path.join(root, name), cwd)
    return ""


def not_run_note(n):
    """-> the note for N `Affected tests:` entries that name nothing in the tree."""
    return f"{n} Affected entry(ies) not run: no such file in the job tree"


def _imported_by_changes(cwd, top):
    """True when a changed or new .py file under cwd has `import top` / `from top`. Git status lists the changes; no git -> False."""
    try:
        st = gitx.run(cwd, "status", "--porcelain", "-z", "-uall", timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return False
    pat = re.compile(rf"^\s*(import|from)\s+{re.escape(top)}\b", re.M)
    for ln in st.stdout.split("\0"):  # -z: raw names, NUL-separated (a rename lists its old name as its own entry, harmless here)
        path = os.path.join(cwd, ln[3:])
        if path.endswith(".py") and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    if pat.search(f.read()):
                        return True
            except OSError:
                continue
    return False


def _in_tree(cwd, top):
    """True when the job tree under cwd holds a package folder or a module file named TOP. AFFECTED_SKIP_DIRS (.git, .wt, ...) are not searched."""
    for _root, dirs, files in os.walk(cwd):
        dirs[:] = [x for x in dirs if x not in AFFECTED_SKIP_DIRS]
        if top in dirs or f"{top}.py" in files:
            return True
    return False


def red_verdict(cwd, c, p):
    """-> (BLOCKED or FAIL, note) of a Test line C that exited non-zero in process P: a missing third-party module or command is BLOCKED; a repo module missing from the import (in the job tree, or imported by the change), or a red test, is FAIL."""
    full = (p.stdout + p.stderr).strip()
    from audit.gate_tail import gate_tail  # here: affected.py imports this module and also runs in a tree with no audit folder

    out = gate_tail(full, TAIL_LINES)  # the failing tests stay when the output is longer than the tail
    missing = re.search(r"No module named '?([\w.]+)", full)
    top = missing.group(1).split(".")[0] if missing else ""
    if missing and not (_in_tree(cwd, top) or _imported_by_changes(cwd, top)):
        return BLOCKED, f"`{c}` cannot run (module {missing.group(1)} not installed):\n{out}"
    if missing:  # a repo module or the dev's own bad import: a red test
        return FAIL, f"`{c}` exited {p.returncode}: repo-local or changed-code import {missing.group(1)} fails:\n{out}"
    if p.returncode in BLOCKED_EXIT or "command not found" in full:
        return BLOCKED, f"`{c}` cannot run (exit {p.returncode}; missing command):\n{out}"
    return FAIL, f"`{c}` exited {p.returncode}:\n{out}"
