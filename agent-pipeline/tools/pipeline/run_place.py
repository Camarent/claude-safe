"""Which folder's code a qrun call tests when the shell stands in another folder (review_guard: a mutation check proves something only in its worktree)."""

import os
import re

from .configuration import BACKLOG_SHELL_RUNNERS, RUN_FOLDER_OPTS

QRUN_FOLDER_OPT = "--cwd"  # the option of qrun.py itself
FOLDER_LETTER = "-C"  # the short one of RUN_FOLDER_OPTS: its value may be attached
REDIRECT_WORD = re.compile(r"(?:\d*|&)[<>]")
PYTHON_WORD = re.compile(r"python[\d.]*$")
PYTHON_ISOLATED = ("-I", "-P")  # python then leaves the current folder out of its import path


def _inside(path: str, root: str) -> bool:
    """-> True when the absolute PATH names ROOT or something in it (`..` resolved; the link a tool is called through counts where it stands)."""
    if not os.path.isabs(path):
        return False
    return any(real == root or real.startswith(root + os.sep) for real in (os.path.normpath(path), os.path.realpath(path)))


def _folders(words: list[str], names: tuple[str, ...]) -> list[str]:
    """-> the value of each folder option of WORDS (`--prefix DIR`, `--prefix=DIR`), NAMES being the options."""
    after = [words[i + 1] if i + 1 < len(words) else "" for i, w in enumerate(words) if w in names]
    return after + [w.partition("=")[2] for w in words if w.startswith("--") and w.partition("=")[0] in names and "=" in w]


def command_folders(command: list[str]) -> list[str]:
    """-> each folder that the words COMMAND name as their place with a folder option (RUN_FOLDER_OPTS, `-CDIR` too). Git is left out: it reads the
    folder, it tests nothing there."""
    if not command or os.path.basename(command[0]) == "git":
        return []
    return [*_folders(command, RUN_FOLDER_OPTS), *(w[2:] for w in command if w.startswith(FOLDER_LETTER) and w != FOLDER_LETTER)]


def _leads_out(word: str, root: str) -> bool:
    """-> True when the argument WORD (or the value in `--name=value`) has a `..` part or is an absolute path outside ROOT."""
    path = word.partition("=")[2] or word
    return ".." in word.split("/") or (os.path.isabs(path) and not _inside(path, root))


def _names_root_only(words: list[str], root: str) -> bool:
    """-> True when every path among the WORDS of a test command is in ROOT, at least one is, and python (if it runs a module) does not import from the
    current folder."""
    paths = [w.partition("=")[2] if w.startswith("-") else w for w in words]
    paths = [p for p in paths if "/" in p]
    imports_here = any(PYTHON_WORD.search(os.path.basename(w)) and "-m" in words[i + 1 :] for i, w in enumerate(words))
    return bool(paths) and all(_inside(p, root) for p in paths) and (not imports_here or any(w in PYTHON_ISOLATED for w in words))


def _plain_words(words: list[str]) -> list[str]:
    """-> the command WORDS without their redirects; [] when one of them is a shell, whose text is not read here."""
    command = [w for w in words if not REDIRECT_WORD.match(w) and w != os.devnull]
    return [] if any(os.path.basename(w) in BACKLOG_SHELL_RUNNERS for w in command) else command


def tests_root(words: list[str], root: str) -> bool:
    """-> True when WORDS, a qrun call (`cs-qrun [options] -- COMMAND`, quotes removed), names the folder ROOT as the place of its run: with qrun's own folder
    option, with a folder option of the command (RUN_FOLDER_OPTS) and no path that leads out of it, or because each path of the command is in ROOT. False when
    the command is the text of a shell, and when it is not clear."""
    if "--" not in words:
        return False
    cut = words.index("--")
    if own := _folders(words[:cut], (QRUN_FOLDER_OPT,)):
        return all(_inside(folder, root) for folder in own)
    command = _plain_words(words[cut + 1 :])
    if not command:
        return False
    folders = _folders(command, RUN_FOLDER_OPTS)
    if not folders:
        return _names_root_only(command, root)
    if "/" in command[0] and not _inside(command[0], root):
        return False
    return all(_inside(folder, root) for folder in folders) and not any(_leads_out(w, root) for w in command[1:])
