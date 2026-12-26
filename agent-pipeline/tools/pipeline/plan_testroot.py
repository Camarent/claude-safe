"""plan_check rules on a `Test:` line: a path that repeats the root of its test runner (the runner runs inside that root), and a front-end runner that runs where it finds no config."""

import fnmatch
import json
import os
import re
import shlex

from .configuration import (
    FRONT_ASSIGN_RE,
    FRONT_CD_WORD,
    FRONT_CONFIG_FLAG,
    FRONT_CONFIG_FLAGS,
    FRONT_CONFIG_GLOBS,
    FRONT_ENV_PREFIXES,
    FRONT_PKG_CONFIG_KEYS,
    FRONT_PKG_FILE,
    FRONT_PKG_MANAGERS,
    FRONT_PKG_RUN_WORD,
    FRONT_PKG_SCRIPTS_KEY,
    FRONT_RUNNERS,
    FRONT_SHELL_FLAG,
    FRONT_SHELLS,
    FRONT_TEST_FILE_RE,
    FRONT_TIMEOUT_WORD,
    FRONT_WRAPPER_VALUE_FLAGS,
    FRONT_WRAPPERS,
    QRUN_WRAPPER,
    TEST_CONFIG_PREFIX,
    TEST_ROOT_PREFIX,
    TEST_ROOTS_KEY,
    TIMEOUT_VALUE_FLAGS,
    project,
)
from .plan_testcmd import test_values
from .shellwords import split_commands
from .util import read_text

SHELL_C_MIN_WORDS = 3  # a `bash -c` command is at least the shell word, the -c flag and the command string


def _root_entries(cfg) -> list[tuple[str, str]]:
    """-> [(runner word, root without slashes)] from cfg `test_roots`; a malformed entry (not a dict, no runner or root text, an empty root) is ignored."""
    raw = cfg.get(TEST_ROOTS_KEY) or []
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("runner"), str) or not isinstance(item.get("root"), str):
            continue
        root = item["root"].strip().strip("/")
        if item["runner"].strip() and root:
            out.append((item["runner"].strip(), root))
    return out


def check_vitest_root(d, tid, workspace) -> list[str]:
    """`testroot:` error for one task: a `Test:` command with a runner of cfg `test_roots` (vitest) gives a path that starts with that runner's root; the error names the path without the root prefix."""
    entries = _root_entries(project(workspace))
    if not entries:
        return []
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        for part in split_commands(value.replace("`", " "), amp=False, newline=False):
            words = part.split()
            for runner, root in entries:
                if runner not in words:
                    continue
                for word in words:
                    path = word[2:] if word.startswith("./") else word
                    if path.startswith(root + "/"):
                        fixed = path[len(root) + 1 :]
                        return [
                            f"{TEST_ROOT_PREFIX} {tid}: Test runs `{part.strip()}` with path `{word}`, which repeats the `{runner}` root `{root}` (the runner runs inside it): use `{fixed}`"
                        ]
    return []


def _package_data(folder) -> dict:
    """-> the parsed package file of FOLDER; {} when it is missing, not JSON or not an object."""
    try:
        with open(os.path.join(folder, FRONT_PKG_FILE), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _package_scripts(repo) -> dict:
    """-> the `scripts` table of the repo-root package file as {name: command text}; {} when there is none."""
    table = _package_data(repo).get(FRONT_PKG_SCRIPTS_KEY)
    if not isinstance(table, dict):
        return {}
    return {k: v for k, v in table.items() if isinstance(k, str) and isinstance(v, str)}


def _timeout_end(words, i) -> int:
    """-> the index of the command after `timeout [flags] DURATION`, the timeout word at I: its flags are skipped with their values (-k, -s), and so is the duration."""
    i += 1
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in TIMEOUT_VALUE_FLAGS else 1
    return i + 1


def _command_words(words, wrappers) -> list[str]:
    """-> WORDS from the command name on: leading environment assignments, WRAPPERS and their flags are dropped, a wrapper flag takes its value from FRONT_WRAPPER_VALUE_FLAGS, `timeout` drops its flags and DURATION, and cs-qrun drops everything up to its `--`."""
    i = 0
    owner = ""  # the wrapper word the flags at I belong to
    while i < len(words):
        name = os.path.basename(words[i])
        if name == QRUN_WRAPPER and "--" in words[i:]:
            i = words.index("--", i) + 1
            owner = ""
        elif name == FRONT_TIMEOUT_WORD:
            i = _timeout_end(words, i)
            owner = ""
        elif name in wrappers:
            owner = name
            i += 1
        elif words[i].startswith("-"):
            i += 2 if words[i] in FRONT_WRAPPER_VALUE_FLAGS.get(owner, ()) else 1
        elif re.match(FRONT_ASSIGN_RE, words[i]):
            i += 1
        else:
            break
    return words[i:]


def _runner_word(words) -> str:
    """-> the FRONT_RUNNERS name when the command of WORDS is one (`node_modules/.bin/vitest` is vitest), also behind a FRONT_WRAPPERS word; '' otherwise: a runner name as an argument runs nothing."""
    command = _command_words(words, FRONT_WRAPPERS)
    name = os.path.basename(command[0]) if command else ""
    return name if name in FRONT_RUNNERS else ""


def _shell_c_part(words) -> bool:
    """True when WORDS run a shell (FRONT_SHELLS) from its command name on, behind cs-qrun: its -c string is read by _shell_c_runner."""
    command = _command_words(words, (QRUN_WRAPPER,))
    return bool(command) and os.path.basename(command[0]) in FRONT_SHELLS


def _shell_c_runner(part) -> tuple[str, list[str]]:
    """-> (runner, words): the runner of the command string of `bash -c` or `sh -c` in PART, read with shlex and split_commands, and the words of that command. A cd in the string, an unclosed quote or no runner gives ('', [])."""
    try:
        command = _command_words(shlex.split(part), (QRUN_WRAPPER,))
        if len(command) < SHELL_C_MIN_WORDS or command[1] != FRONT_SHELL_FLAG:
            return "", []
        subs = [shlex.split(sub) for sub in split_commands(command[2], amp=False, newline=False)]
    except ValueError:
        return "", []
    if any(FRONT_CD_WORD in sub for sub in subs):
        return "", []
    for sub in subs:
        runner = _runner_word(sub)
        if runner:
            return runner, sub
    return "", []


def _front_runner(part, repo) -> tuple[str, list[str]]:
    """-> (runner, script words): the front-end runner a command part runs, and the words of the package script that runs it ([] when the part runs it itself); ('', []) when it runs none or the script changes folder first."""
    words = part.split()
    runner = _runner_word(words)
    if runner:
        return runner, []
    command = _command_words(words, (QRUN_WRAPPER,))
    if _shell_c_part(words):
        return _shell_c_runner(part)
    if not command or command[0] not in FRONT_PKG_MANAGERS:
        return "", []
    rest = command[1:]
    if rest and rest[0] == FRONT_PKG_RUN_WORD:
        rest = rest[1:]
    if not rest:
        return "", []
    script = _package_scripts(repo).get(rest[0], "")
    script_words = script.split()
    if FRONT_CD_WORD in script_words:
        return "", []
    for sub in split_commands(script, amp=False, newline=False):
        runner = _runner_word(sub.split())
        if runner:
            return runner, script_words
    return "", []


def _repo_path(word) -> str | None:
    """-> the normalised repo-relative path of a Test: word (`./` dropped), or None when it is absolute or leaves the repo: no folder walk for it."""
    path = os.path.normpath(word[2:] if word.startswith("./") else word)
    if os.path.isabs(path) or path == os.pardir or path.startswith(os.pardir + os.sep):
        return None
    return path


def _holds_config(folder, runner) -> bool:
    """True when FOLDER (a path) holds a config of RUNNER: a file by one of its FRONT_CONFIG_GLOBS basenames (no recursion), or its FRONT_PKG_CONFIG_KEYS key in the package file."""
    if FRONT_PKG_CONFIG_KEYS.get(runner) in _package_data(folder):
        return True
    try:
        names = os.listdir(folder)
    except OSError:
        return False
    return any(fnmatch.fnmatch(name, glob) for name in names for glob in FRONT_CONFIG_GLOBS[runner])


def _folders_above(path) -> list[str]:
    """-> the folders of a relative PATH from its own folder up to, not including, the repo root (`web/tests/a.ts` -> `web/tests`, `web`)."""
    out = []
    folder = os.path.dirname(path)
    while folder:
        out.append(folder)
        folder = os.path.dirname(folder)
    return out


def _passes_config_flag(words) -> bool:
    """True when the Test: part names its config or folder: a config, root, dir or prefix flag, or an environment assignment of the runner."""
    for word in words:
        name = word.split("=", 1)[0]
        if name in FRONT_CONFIG_FLAGS:
            return True
        if "=" in word and name.startswith(FRONT_ENV_PREFIXES):
            return True
    return False


def _config_folder(words, repo, runner) -> tuple[str, str] | None:
    """-> (word, folder) for the first test-file WORD of WORDS whose folder above it, up to the repo root, holds a config of RUNNER; None when no word does."""
    for word in words:
        path = _repo_path(word)
        if path is None or word.startswith("-") or "=" in path or "/" not in path or not re.search(FRONT_TEST_FILE_RE, path):
            continue
        for folder in _folders_above(path):
            if _holds_config(os.path.join(repo, folder), runner):
                return word, folder
    return None


def _no_config_error(tid, part, runner, word, folder) -> str:
    """-> the `test-config:` error text for PART: RUNNER runs from the repo root, and FOLDER holds its config above the test file WORD."""
    return f"{TEST_CONFIG_PREFIX} {tid}: Test runs `{part.strip()}` with `{runner}` from the repo root, which holds no {runner} config, but `{folder}` holds one above the test file `{word}`: run from `{folder}`, or pass the config with `{FRONT_CONFIG_FLAG}` or an environment flag"


def check_front_config(d, tid, repo) -> list[str]:
    """`test-config:` error for one task: a Test: part runs a front-end runner from the repo root, which holds no config of that runner, and it names a test file in a folder that holds one. The error names that folder and the two fixes. A part after a `cd` runs elsewhere and is not checked."""
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        for part in split_commands(value.replace("`", " "), amp=False, newline=False):
            words = [w.strip("'\"") for w in part.split()]  # a shell -c string leaves its quotes on its first and last word
            if FRONT_CD_WORD in words:
                break
            runner, script_words = _front_runner(part, repo)
            flags = script_words if _shell_c_part(part.split()) else words + script_words  # the -c of a shell is no runner flag
            if not runner or _holds_config(repo, runner) or _passes_config_flag(flags):
                continue
            found = _config_folder(words, repo, runner)
            if found:
                return [_no_config_error(tid, part, runner, *found)]
    return []
