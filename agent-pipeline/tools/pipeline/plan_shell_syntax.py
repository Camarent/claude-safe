"""plan.py shell syntax: a done_when or Test command must parse in bash, must not loop over an empty quoted word, and must not hold a stray `//` token. The command is parsed only (`bash -n`), never run, and it reaches bash as one argv item."""

import re
import subprocess

from .configuration import SYNTAX_CHECK_SHELL, SYNTAX_TIMEOUT_S

# one shell word: unquoted characters, backslash escapes, single- or double-quoted runs
WORD_RE = re.compile(r"""(?:[^\s'"\\]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+""", re.DOTALL)
EMPTY_WORDS = ('""', "''")
STRAY_SLASHES = "//"


def _words(cmd: str) -> list[str]:
    """-> the raw shell words of CMD, quotes kept, so a quoted `//` never equals STRAY_TOKEN."""
    return [m.group(0) for m in WORD_RE.finditer(cmd)]


def _empty_loop_word(words: list[str]) -> str:
    """-> the empty quoted word in a `for NAME in ...` word list, '' when none."""
    for i, word in enumerate(words):
        if word != "for" or i + 3 >= len(words) or words[i + 2] != "in":
            continue
        for item in words[i + 3 :]:
            core = item.rstrip(";")
            if core in EMPTY_WORDS:
                return core
            if core != item or core == "do":
                break
    return ""


def shell_syntax_problem(cmd: str) -> str | None:
    """-> problem text for a command bash cannot parse, loops over an empty quoted word or holds a stray `//` token; None for a clean command."""
    try:
        r = subprocess.run([*SYNTAX_CHECK_SHELL, cmd], capture_output=True, text=True, errors="replace", timeout=SYNTAX_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        return f"`{cmd}`: bash -n timed out after {SYNTAX_TIMEOUT_S} s"
    if r.returncode:
        return f"`{cmd}` does not parse in bash: {(r.stderr or r.stdout).strip()}"
    words = _words(cmd)
    if empty := _empty_loop_word(words):
        return f"`{cmd}`: for loop over an empty quoted word {empty}: the loop variable expands to nothing"
    if any(word.rstrip(";") == STRAY_SLASHES for word in words):
        return f"`{cmd}`: stray `{STRAY_SLASHES}` token outside quotes"
    return None
