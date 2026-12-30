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
    TEST_EXT_CLASS,
)
from .configuration import (
    JOB_CHECK_TAIL_LINES as TAIL_LINES,
)

SHELL_END_WORDS = ("|", "|&", ";", "||", "&")  # a word that ends the first command of a Test line part
REDIRECT_RE = re.compile(r"(?:\d*|&)(?:>>|>\||>&|>|<<<|<&|<)")  # a redirect word; its target is in the word or is the next one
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


def _test_class(name):
    """-> the runner class of the test file NAME (a pytest node id is cut off): its extension's class in TEST_EXT_CLASS, else the bare extension."""
    ext = os.path.splitext(name.split(MARKER_NODE_SEP)[0])[1].lstrip(".")
    return TEST_EXT_CLASS.get(ext, ext)


def _kept_tail(words, cwd):
    """-> the words of a Test line tail that a changed-test run keeps: options (not AFFECTED_DROP_OPTS, with their
    value), the value of a kept option (`-m browser`), path words (`tests/unit`) and bare words naming an existing
    directory under CWD (`tests`). Other bare words are dropped."""
    out = []
    after_opt = False  # the word before was a kept option, so this word is its value
    skip_value = False  # the word before was a dropped option, so this word is its value
    for w in words:
        if skip_value:
            skip_value = after_opt = False
            continue
        name, eq, _ = w.partition("=")
        if name in AFFECTED_DROP_OPTS:
            skip_value = not eq
            after_opt = False
        elif w.startswith("-k") and not w.startswith("--"):
            after_opt = False  # `-klisted_once`: dropped option, its value is in the word
        elif w.startswith("-"):
            out.append(w)
            after_opt = True
        else:
            if after_opt or REPO_PATH_SEP in w or os.path.isdir(os.path.join(cwd, w)):
                out.append(w)
            after_opt = False
    return out


def _command_words(argv):
    """-> the words of the first command of ARGV: cut at a pipe or `;`, without its redirects and their targets."""
    out: list[str] = []
    target = False  # the word before was a bare redirect, so this word is its target
    for word in argv:
        if target:
            target = False
        elif word in SHELL_END_WORDS:
            break
        elif m := REDIRECT_RE.match(word):
            target = m.end() == len(word)
        else:
            out.append(word)
    return out


def runner_prefixes(parts, cwd):
    """-> [(argv before the test-file argument, True when that argument is a repo path, class of that test file, argv after the test-file arguments without any test file)] for each Test line part PARTS that names a test file after a runner word, in Test line order. The last item keeps options such as `-m browser` and drops `-k expr` (also `-kexpr`) and `--deselect`. A shell-string part (shell_argv) is never a runner."""
    out = []
    for part in parts:
        argv = _command_words(split(part))
        if shell_argv(argv):
            continue
        sel = argv_selectors(argv)
        if sel and argv.index(sel[0]):
            tail = _kept_tail([t for t in argv[argv.index(sel[0]) + 1 :] if t not in sel], cwd)
            out.append((argv[: argv.index(sel[0])], REPO_PATH_SEP in sel[0], _test_class(sel[0]), tail))
    return out


def changed_test_files(cwd, base):
    """-> (runnable, skipped): the test files the job diff against BASE changes or adds and that exist in CWD, as sorted repo paths. A file under an AFFECTED_SKIP_DIRS folder is skipped (the runner cannot discover it). Deleted files and helpers (basename not AFFECTED_TEST_NAME_RE, conftest) are in neither."""
    tracked = gitx.try_out(cwd, "diff", "--name-only", "--diff-filter=d", base, timeout=GIT_TIMEOUT_S) or ""
    new = gitx.try_out(cwd, "ls-files", "--others", "--exclude-standard", timeout=GIT_TIMEOUT_S) or ""
    names = {n for n in (*tracked.splitlines(), *new.splitlines()) if n and os.path.isfile(os.path.join(cwd, n))}
    runnable: list[str] = []
    skipped: list[str] = []
    for name in sorted(names):
        if name in AFFECTED_NOT_TEST_PATHS or not re.fullmatch(AFFECTED_TEST_NAME_RE, os.path.basename(name)):
            continue
        in_skipped_dir = any(p in AFFECTED_SKIP_DIRS for p in name.split(REPO_PATH_SEP)[:-1])
        (skipped if in_skipped_dir else runnable).append(name)
    return runnable, skipped


def split_by_runner(todo, runners):
    """-> (groups, rest): TODO files grouped by their runner class when RUNNERS (class -> prefix) holds that class, the rest in REST."""
    groups: dict[str, list[str]] = {}
    rest: list[str] = []
    for n in todo:
        cls = _test_class(n)
        if cls in runners:
            groups.setdefault(cls, []).append(n)
        else:
            rest.append(n)
    return groups, rest


def affected_file(cwd, item):
    """-> the repo path of one `Affected tests:` entry in CWD, or "" when it is no test file to run: prose after the path is dropped, `conftest.py` and a path that is not a file are skipped, a bare name is looked up under the tree."""
    words = item.replace("`", " ").split()
    name = words[0] if words else ""
    if not name.endswith(".py") or os.path.basename(name) == AFFECTED_SKIP_FILE:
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
    return f"{n} Affected entry(ies) not run: no such test file in the job tree, or conftest.py"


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
    out = "\n".join(full.splitlines()[-TAIL_LINES:])
    missing = re.search(r"No module named '?([\w.]+)", full)
    top = missing.group(1).split(".")[0] if missing else ""
    if missing and not (_in_tree(cwd, top) or _imported_by_changes(cwd, top)):
        return BLOCKED, f"`{c}` cannot run (module {missing.group(1)} not installed):\n{out}"
    if missing:  # a repo module or the dev's own bad import: a red test
        return FAIL, f"`{c}` exited {p.returncode}: repo-local or changed-code import {missing.group(1)} fails:\n{out}"
    if p.returncode in BLOCKED_EXIT or "command not found" in full:
        return BLOCKED, f"`{c}` cannot run (exit {p.returncode}; missing command):\n{out}"
    return FAIL, f"`{c}` exited {p.returncode}:\n{out}"
